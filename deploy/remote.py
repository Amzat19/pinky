"""Run one command on the Sprite: python deploy/remote.py "python3 -m pinky.sweep" [seconds]"""
import json
import sys

import setup

answer = setup.run(f"cd {setup.HOME} && {sys.argv[1]}", int(sys.argv[2]) if len(sys.argv) > 2 else 120)
last = json.loads(answer.strip().splitlines()[-1]) if isinstance(answer, str) else answer
print(last.get("stdout", ""), last.get("stderr", ""), last.get("error", ""), sep="")
sys.exit(last.get("exit_status") or 0)
