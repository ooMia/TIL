# -*- coding: utf-8 -*-
"""token_ctl.py 의 --save-cmd / --read-cmd 대역(파일 입출력) 도우미.

사용: python3 io_helper.py save PATH   (stdin 전체를 PATH 에 쓴다)
      python3 io_helper.py dump PATH   (PATH 첫 줄을 stdout 으로 낸다)
      python3 io_helper.py fail CODE   (CODE 로 실패한다)
"""
import sys
from pathlib import Path

mode, path = sys.argv[1], sys.argv[2]
if mode == "save":
    Path(path).write_bytes(sys.stdin.buffer.read())
elif mode == "dump":
    data = Path(path).read_text(encoding="utf-8")
    sys.stdout.write(data.splitlines()[0] + "\n")
elif mode == "fail":
    sys.stderr.write("io helper fail\n")
    sys.exit(int(path))
else:
    sys.stderr.write("unknown mode\n")
    sys.exit(2)
