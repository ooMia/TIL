# -*- coding: utf-8 -*-
"""--ssh-cmd 대역: 원격 명령(`python3 -`)을 현재 인터프리터로 대신 실행한다.

원격 명령 stdin 은 로그 파일에 기록하고, HOME/USERPROFILE 을 원격 폴더로 바꿔 실행한다.
사용: python3 fake_ssh.py REMOTE_DIR LOG_FILE STDIN_FILE python3 -
"""
import json
import os
import subprocess
import sys

root, log, stdin_file, *parts = sys.argv[1:]
if parts and parts[0] in ("python3", "python"):
    parts[0] = sys.executable
data = sys.stdin.buffer.read()
record = {
    "remote_cmd": " ".join(parts[:1]),
    "stdin": data.decode("utf-8", "replace"),
}
with open(log, "a", encoding="utf-8") as fh:
    fh.write(json.dumps(record) + "\n")
with open(stdin_file, "w", encoding="utf-8") as fh:
    fh.write(data.decode("utf-8", "replace"))
env = dict(os.environ)
env["HOME"] = root
env["USERPROFILE"] = root
proc = subprocess.run(parts, input=data, cwd=root, env=env, capture_output=True)
sys.stdout.buffer.write(proc.stdout)
sys.stderr.buffer.write(proc.stderr)
sys.exit(proc.returncode)
