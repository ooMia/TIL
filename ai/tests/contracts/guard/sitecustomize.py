# -*- coding: utf-8 -*-
"""T4 오프라인 계약 테스트의 런타임 egress 가드.

계약 테스트 샌드박스가 자식 Python 프로세스에 `PYTHONPATH=<contracts>/guard` 를
주입하면 이 모듈이 자동으로 import 되어 감사 훅(audit hook)을 설치한다.
`T4_EGRESS_LOG` 가 설정된 경우에만 동작한다(일반 실행에는 영향 0).

허용(loopback): 127.0.0.0/8, ::1, localhost, 빈 호스트, AF_UNIX 경로.
차단(비-loopback): socket.connect 와 socket.getaddrinfo 를 막고 T4_EGRESS_LOG 에 한 줄 남긴다.
"""
import ipaddress
import os
import sys

_LOG = os.environ.get("T4_EGRESS_LOG")


def _allowed(host):
    if host is None:
        return True
    if isinstance(host, (bytes, bytearray)):
        host = host.decode("utf-8", "replace")
    text = str(host).strip().lower()
    if text in ("", "localhost", "localhost."):
        return True
    try:
        return ipaddress.ip_address(text.split("%")[0]).is_loopback
    except ValueError:
        return False


def _record(what):
    if not _LOG:
        return
    try:
        with open(_LOG, "a", encoding="utf-8") as fh:
            fh.write(what + "\n")
    except OSError:
        pass


def _hook(event, args):
    if event == "socket.connect":
        _sock, addr = args
        if isinstance(addr, str):
            return  # AF_UNIX 파일 경로
        if isinstance(addr, (bytes, bytearray)):
            return
        if isinstance(addr, tuple) and len(addr) >= 2:
            host = addr[0]
            if not _allowed(host):
                _record("socket.connect %s:%s" % (host, addr[1]))
                raise PermissionError(
                    "T4 offline guard: non-loopback connect blocked: %s:%s" % (host, addr[1])
                )
    elif event == "socket.getaddrinfo":
        host = args[0] if args else None
        if not _allowed(host):
            _record("socket.getaddrinfo %s" % (host,))
            raise PermissionError(
                "T4 offline guard: non-loopback DNS blocked: %s" % (host,)
            )


if _LOG:
    sys.addaudithook(_hook)
