"""Use the old measurements if present, with no silent restart of an incomplete run."""
from pathlib import Path
import sys
import subprocess
from app.config import ROOT

def main():
    old=Path('C:/course-shop-original/course-shop-original')
    def run(*cmd):
        subprocess.run([sys.executable,*cmd],check=True,cwd=ROOT)
    run('dual.py','check')
    subprocess.run(['docker','info','--format','{{.ServerVersion}}'],check=True)
    batches=sorted((f for base in (ROOT,old,old.parent) for f in (base/'artifacts').glob('qwen-*')),key=lambda f:f.name)
    if batches:
        latest=batches[-1]
        if not all((latest/(name+'.json')).is_file() for name in ['baseline','candidate','candidate-verified']):
            raise SystemExit('Оценка ещё не завершена. Повторите команду после окончания start.py live. '+str(latest))
        print('Повторное использование',latest,flush=True)
        run('dual.py','import','--from-dir',str(latest))
    else:
        print('Готовых запусков нет. Запускаю оценку Qwen.',flush=True)
        run('dual.py','live')

if __name__=='__main__':
    main()
