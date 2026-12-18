"""Orchestrate the two courses from one measured campaign, on a Windows Docker host."""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time
import uuid
from urllib.parse import urlsplit
import httpx
from app.config import ROOT
from app.monitor import read_jsonl, report
from eval.campaign import configure, report as campaign_report
from ops.verify import PROFILES,load,decisions,key
from pipeline.lifecycle import read,write
from pipeline.release_evidence import collect

os.chdir(ROOT)
STATE=ROOT/'runtime/dual-last.json'


def command(*args, capture=False, **kwargs):
    r=subprocess.run(list(map(str,args)),check=True,stdout=subprocess.PIPE if capture else None,**kwargs)
    return r.stdout.decode('utf-8').strip() if capture else None


def docker(*args,**kwargs):
    return command('docker',*args,**kwargs)


def find_input(path):
    if path:
        return path.resolve()
    options=sorted((ROOT/'artifacts').glob('qwen-*'))
    if not options:
        raise SystemExit('Нет сохранённого Qwen. Запустите python dual.py live или укажите --from-dir.')
    return options[-1]


def configure_connection(path):
    path=path or (ROOT/'.env' if (ROOT/'.env').exists() else Path('C:/course-support-agent-reviewed/.env'))
    if path.is_file():
        configure(path)
    else:
        raise SystemExit('Укажите --env-file с местом хранения настроек Qwen.')
    address=os.environ['QWEN_BASE_URL']
    url=urlsplit(address)
    if not url.hostname or url.username or url.password or url.query or url.fragment:
        raise SystemExit('Используйте обычный адрес API без токена и параметров в URL.')
    if url.hostname in ('127.0.0.1','localhost','::1'):
        os.environ['QWEN_BASE_URL']=url._replace(netloc='host.docker.internal'+(':'+str(url.port) if url.port else '')).geturl()
    return path


def env_flags(names):
    return [flag for name in names if name in os.environ for flag in ('-e',name)]


def launch(s,action,*extra):
    options=['--rm','--mount','type=volume,source='+s['volume']+',target=/work/runtime']
    if action in ('ui','airflow'):
        options+=['-p','127.0.0.1:'+('5051:5000' if action=='ui' else '8085:8080')]
    else:
        options+=['--network','none']
    if action=='run':
        options+=['--mount',f"type=bind,source={ROOT/s['input']},target=/measurements,readonly"]
    options+=env_flags(['QWEN_MODEL','QWEN_MODEL_REVISION','QWEN_MAX_TOKENS','QWEN_TEMPERATURE','QWEN_TIMEOUT'])
    docker('run',*options,'-e','BUILD_COMMIT='+s['commit'],s['ops'],action,*extra)


def export(s,folder):
    temp=docker('create','--mount','type=volume,source='+s['volume']+',target=/work/runtime',s['ops'],'run',capture=True)
    try:
        folder.mkdir(exist_ok=True,parents=True)
        docker('cp',temp+':/work/runtime/export/.',folder)
    finally:
        docker('rm',temp)


def smoke(s,folder,release,label):
    dest=folder/'deployment'/label
    dest.mkdir(parents=True,exist_ok=False)
    pointer=dest/'active.json'
    write(pointer,release)
    name='shop-verify-'+uuid.uuid4().hex[:12]
    args=['--name',name,'-p','127.0.0.1::8080','-e','USE_PUBLISHED_RELEASE=1',
          '--mount',f'type=bind,source={pointer},target=/app/runtime/release/active.json,readonly']
    args+=env_flags(['QWEN_MODEL','QWEN_MODEL_REVISION','QWEN_MAX_TOKENS','QWEN_TIMEOUT','QWEN_TEMPERATURE','QWEN_BASE_URL','QWEN_API_KEY'])
    cid=docker('run','-d',*args,s['api'],capture=True)
    try:
        url='http://'+docker('port',cid,'8080/tcp',capture=True).splitlines()[0]
        for _ in range(60):
            try:
                if httpx.get(url+'/health',timeout=2,trust_env=False).status_code==200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(1)
        else:
            raise RuntimeError('API not ready')
        result=collect(s['api'],name,pointer,url)
        write(dest/'smoke.json',result)
        docker('cp',cid+':/app/runtime/requests.jsonl',dest/'requests.jsonl')
        write(dest/'monitor.json',report(read_jsonl(dest/'requests.jsonl')))
    finally:
        docker('rm','-f',cid)


def describe(folder,summary,s):
    active=summary['active']
    lines=['# Результаты проверки и отката выпуска','',
           'Коммит интеграции `'+s['commit']+'`. Образ API `'+s['api']+'`.','',
           'Реестр shop-agent, эксперимент shop-agent-lifecycle. Активная версия '+active['release_id']+
           ', профиль '+active['profile']+', MLflow run `'+active['run_id']+'`.','',
           'SHA-256 исходных файлов агента `'+active['source_hash']+'`.','',
           '[Сравнение и ошибки](measurements/REPORT.md) · [Запуски и зависимости DAG](summary.json)','',
           '| Профиль | Run ID | Успех | Решение |','|---|---|---:|---|']
    for name in PROFILES:
        v=read(folder/name/'validation.json')
        lines.append(f"| [{name}]({name}/manifest.json) | {summary['runs'][name]} | {v['summary']['success_rate']:.2%} | [{v['decision_type']}]({name}/validation.json) |")
    lines+=['','## Airflow','']
    for r in summary['dag_runs']:
        lines.append(f"- {r['profile']} {r['run_id']} → {r['state']} ({r['tasks']['validate']}, {r['tasks']['publish']})")
    lines+=['','Контрольные суммы результатов сохранились при повторе.','', '## Проверки сервиса','']
    for result in sorted((folder/'deployment').glob('*/monitor.json')):
        label=result.parent.name
        lines.append(f'- {label} · [Ответы](deployment/{label}/smoke.json) · [Мониторинг](deployment/{label}/monitor.json)')
    if len(summary['releases'])<2:
        lines.append('Для проверки отката нужна вторая допущенная версия. Откат не выполнялся.')
    (folder/'RESULTS.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    path=ROOT/'project_passport.md'
    marker='<!-- DUAL-RESULTS -->'
    base=path.read_text(encoding='utf-8').split(marker)[0].rstrip()
    link=(folder/'RESULTS.md').relative_to(ROOT).as_posix()
    path.write_text(base+'\n\n'+marker+'\n\n[Результаты интеграции]('+link+')\n\n'+'\n'.join(lines[2:7])+'\n',encoding='utf-8')


def deploy(s):
    folder=ROOT/s['output']
    summary=read(folder/'summary.json')
    active=summary['active']
    stamp=uuid.uuid4().hex[:6]
    launch(s,'switch',active['release_id'])
    smoke(s,folder,active,stamp+'-1-active')
    if len(summary['releases'])>=2:
        previous=summary['releases'][-2]
        try:
            launch(s,'switch',previous['release_id'])
            smoke(s,folder,previous,stamp+'-2-rollback')
        finally:
            launch(s,'switch',active['release_id'])
        smoke(s,folder,active,stamp+'-3-restored')
    export(s,folder)
    describe(folder,summary,s)
    print('Готово',folder/'RESULTS.md')


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('mode',choices=['live','import','deploy','ui','airflow','check'])
    parser.add_argument('--from-dir',type=Path)
    parser.add_argument('--env-file',type=Path)
    args=parser.parse_args()
    if args.mode in ('ui','airflow'):
        return launch(read(STATE),args.mode)
    if args.mode=='check':
        return command(sys.executable,'-m','unittest','ops.test_dual','-v')
    if args.mode=='live':
        env=args.env_file or (ROOT/'.env' if (ROOT/'.env').is_file() else Path('C:/course-support-agent-reviewed/.env'))
        command(sys.executable,'start.py','live','--env-file',env)
    configure_connection(args.env_file)
    if args.mode=='deploy':
        return deploy(read(STATE))
    folder=find_input(args.from_dir)
    data=load(folder)
    gates=decisions(data)
    for name,v in gates.items():
        print(name,v['decision_type'],v['reasons'])
    if gates['baseline']['passed'] or not any(gates[n]['passed'] for n in PROFILES[1:]):
        raise SystemExit('Для демонстрации нужны блокировка baseline и допущенный кандидат. См. отчёт Qwen.')
    commit=command('git','rev-parse','HEAD',capture=True)
    command('git','diff','--quiet','HEAD','--','app','shop','prompts','profiles','pipeline','dags','eval','tests','ops','dual.py','Dockerfile','requirements.txt','requirements-ops.txt')
    docker('version','--format','{{.Server.Version}}')
    id=key(folder)+'-'+uuid.uuid4().hex[:6]
    target=ROOT/'artifacts'/('dual-'+id)
    dest=target/'measurements'
    dest.mkdir(parents=True)
    for name in PROFILES:
        shutil.copyfile(folder/(name+'.json'),dest/(name+'.json'))
    campaign_report(dest,list(data.values()),True)
    write(target/'import.json',dict(measured_at={k:v['created_at'] for k,v in data.items()},
        import_python=platform.python_version(),integration_commit=commit,
        measurement_command='python start.py live',source_hash=data['baseline']['version']['source_hash'],
        note='Imported by exact source and dataset hashes. No inference in Airflow. Import environment may differ from measurement host.'))
    report_file=ROOT/'REPORT.md'
    marker='<!-- IMPORTED-CAMPAIGN -->'
    clean=report_file.read_text(encoding='utf-8').split(marker)[0].rstrip()
    link=(dest/'REPORT.md').relative_to(ROOT).as_posix()
    table=(dest/'REPORT.md').read_text(encoding='utf-8').split('## Доля')[0].split('| Профиль')[1]
    if '<!-- QWEN-CAMPAIGN -->' not in clean:
        report_file.write_text(clean+'\n\n'+marker+'\n## Оценка с Qwen\n\n[Подробные результаты]('+link+')\n\n| Профиль'+table,encoding='utf-8')
    s=dict(volume='course-dual-'+id,api='course-dual-api:'+commit[:12],ops='course-dual-ops:'+commit[:12],
           input=dest.relative_to(ROOT).as_posix(),output=target.relative_to(ROOT).as_posix(),commit=commit)
    context=subprocess.check_output(['git','archive','--format=tar','HEAD'])
    for kind,file in [('ops','ops/Dockerfile'),('api','Dockerfile')]:
        docker('build','--build-arg','BUILD_COMMIT='+commit,'-f',file,'-t',s[kind],'-',input=context)
    docker('volume','create',s['volume'])
    write(STATE,s)
    try:
        launch(s,'run')
    finally:
        export(s,target)
    deploy(s)


if __name__=='__main__':
    main()
