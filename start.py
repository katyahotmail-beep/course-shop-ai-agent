"""Run from an extracted copy of the project, Python 3.11+."""
from pathlib import Path
import argparse
import os
import subprocess
import sys

ROOT=Path(__file__).resolve().parent


def call(*args):
    status=subprocess.run([sys.executable,"-m",*args],cwd=ROOT).returncode
    if status:
        raise SystemExit(status)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("mode", choices=["check","chat","live","demo"], nargs="?",default="check")
    parser.add_argument("--env-file",type=Path)
    args=parser.parse_args()
    os.environ["PYTHONUTF8"]="1"
    if args.mode=="demo":
        return call("app.cli","--offline")
    if args.mode=="check":
        call("unittest","discover","-v")
        call("pipeline.gate","--self-test")
        call("eval.retrieval_benchmark")
        call("eval.limits")
        return call("eval.campaign")
    env=args.env_file or ROOT/".env"
    if not args.env_file and not env.exists():
        old=Path("C:/course-support-agent-reviewed/.env")
        if os.name=="nt" and old.is_file():
            env=old
    if args.mode=="chat":
        if env.is_file() or args.env_file:
            from eval.campaign import configure
            configure(env)
        return call("app.cli","--profile","candidate-verified")
    call("unittest","discover")
    options=["--env-file",str(env.resolve())] if env.is_file() or args.env_file else []
    call("eval.campaign","--live",*options)


if __name__=="__main__":
    main()
