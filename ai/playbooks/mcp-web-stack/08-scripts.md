# 08. 보조 스크립트 카탈로그 (비밀값 제거)

> 2026-12-22 시점 보조 스크립트 카탈로그다. 현행 CI 표준 이름·워크플로는 [06-ci-secrets.md](06-ci-secrets.md)와 `scripts/`를 기준으로 한다.

[← 이전: 07-verify.md](07-verify.md) · [진입점 README](README.md)

이 문서는 2026-12-22 배포·검증에 실제로 쓴 내부 보조 스크립트 6개를 **비밀값·실제 접속 값만 치환해** 수록한다. 원본은 작업 워크스페이스의 `.scratch/`에 있었고 TIL에는 넣지 않았다. 여기 실린 코드에는 실제 호스트 IP·계정 값·Quick Tunnel URL·토큰·개인키·지문이 없고 **환경변수 이름만** 있다.

> 공통 원칙: 개인키·토큰·비밀번호는 환경변수로만 받아 **메모리에서만** 쓰고, 표준출력·파일·로그에 출력하지 않는다. 오류 메시지에도 값을 넣지 않는다.

## 한눈에 보기

| 스크립트 | 역할 | 입력 환경변수 | 기대 출력 |
| --- | --- | --- | --- |
| `ssh_exec.py` | 1차 VM(모두의AI실험실) SSH/SFTP 헬퍼. 원격 명령·스크립트 실행, 파일 전송, 디렉터리 tar 동기화 | `SSH_HOST`, `SSH_USER`, (선택 `SSH_PORT`), `MODUAI_SSH_KEY_B64` 또는 `MODUAI_SSH_PRIVATE_KEY` 또는 `MODUAI_SSH_PASSWORD` | 원격 stdout + 마지막 `[EXIT n]`, 파일 전송 시 `PUT_OK`/`GET_OK` |
| `gcp_ssh.py` | GCP 1-Gateway VM SSH/SFTP 헬퍼 | `GCP_GATEWAY_SSH_HOST`, `GCP_GATEWAY_SSH_USER`, (선택 `GCP_GATEWAY_SSH_PORT`), `MODUAI_SSH_KEY_B64` | 원격 stdout + `[EXIT n]` |
| `gcp_token_pipe.py` | GCP VM `.env`에서 지정 키 값만 stdout으로 출력 → vault 등으로 파이프 | `MODUAI_SSH_KEY_B64`, `GCP_GATEWAY_SSH_HOST`, `GCP_GATEWAY_SSH_USER`, (선택 `GCP_REMOTE_ENV`) | 값만(줄바꿈 없음), 오류는 stderr |
| `verify_crawl4ai.py` | 1차 VM의 외부 HTTPS 검증(토큰은 SSH로 VM `.env`에서 메모리로만 읽음) | `MCP_BASE_URL`, `MODUAI_SSH_KEY_B64`, `SSH_HOST`, `SSH_USER`, (선택 `SSH_PORT`, `MODUAI_REMOTE_ENV`) | 상태 코드·서버 정보·도구 목록·search 미리보기·crawl4ai 결과 요약 |
| `gcp_verify_mcp.py` | GCP 1-Gateway VM 외부 HTTPS 검증(토큰은 환경변수) | `MCP_BASE_URL`, `MCP_BEARER_TOKEN`, (선택 `CRAWL4AI_TEST_URL`) | `[health] … SUMMARY: {...}` |
| `moduai_pubkey.py` | SSH 개인키에서 OpenSSH 공개키 한 줄과 지문 추출(개인키 비출력) | `MODUAI_SSH_KEY_B64` | `PUBKEY_LINE=`, `PUBKEY_TYPE=`, `BITS=`, `SHA256_FP=`, `MD5_FP=` |

### 공통 준비

- Python 3 + `paramiko`. 작업 워크스페이스에서는 `.scratch/sshvenv` 가상환경을 만들어 썼다.

```bash
python3 -m venv .scratch/sshvenv
.scratch/sshvenv/bin/pip install paramiko
.scratch/sshvenv/bin/python .scratch/ssh_exec.py -c 'uname -a'
```

### 원본에서 치환한 것

| 원본 값 | 이 문서의 처리 |
| --- | --- |
| 1차 VM 호스트 IP·사용자·포트 상수 | `SSH_HOST`, `SSH_USER`, `SSH_PORT` 환경변수 |
| GCP VM 호스트 IP·사용자·포트 상수 | `GCP_GATEWAY_SSH_HOST`, `GCP_GATEWAY_SSH_USER`, `GCP_GATEWAY_SSH_PORT` 환경변수 |
| GCP 원격 `.env` 절대경로의 계정 이름 | `GCP_REMOTE_ENV`(기본 `/home/${GCP_GATEWAY_SSH_USER}/mcp-web-stack/.env`) |
| 1차 VM 원격 `.env` 경로 | `MODUAI_REMOTE_ENV`(기본 `/root/mcp-web-stack/.env`) |
| 실제 `https://<random>.trycloudflare.com` 기본값 | `MCP_BASE_URL` 환경변수(기본값 없음 → 없으면 즉시 종료) |
| 개인키·base64·비밀번호·토큰 | 코드에 없음. 환경변수 이름만 |

---

## 1. `ssh_exec.py` — 1차 VM SSH/SFTP 헬퍼

**목적:** 1차 VM(모두의AI실험실)에 명령을 실행하고(`-c` 또는 stdin 스크립트), SFTP로 파일을 주고받으며, `.env`·`searxng/settings.yml`을 뺀 디렉터리를 tar로 동기화한다. 개인키는 base64 한 줄(`MODUAI_SSH_KEY_B64`)·PEM 원문(`MODUAI_SSH_PRIVATE_KEY`)·비밀번호(`MODUAI_SSH_PASSWORD`) 중 하나로 받는다. BOM·리터럴 `\n`·한 줄로 뭉개진 PEM도 메모리에서 복원한다.

**입력:** `SSH_HOST`(필수), `SSH_USER`(기본 `root`), `SSH_PORT`(기본 `22`), `MODUAI_SSH_KEY_B64` 또는 `MODUAI_SSH_PRIVATE_KEY` 또는 `MODUAI_SSH_PASSWORD`, 선택 `--timeout SECONDS`(기본 180).

**사용 예**

```bash
export SSH_HOST="<SSH_HOST>"
export SSH_USER="<SSH_USER>"
export MODUAI_SSH_KEY_B64="<SSH 키 base64>"

.scratch/sshvenv/bin/python .scratch/ssh_exec.py -c 'uname -a && free -h'
.scratch/sshvenv/bin/python .scratch/ssh_exec.py < script.sh
.scratch/sshvenv/bin/python .scratch/ssh_exec.py --put local.txt /tmp/local.txt
.scratch/sshvenv/bin/python .scratch/ssh_exec.py --get /root/mcp-web-stack/.runtime/connection-info.txt ./connection-info.txt
.scratch/sshvenv/bin/python .scratch/ssh_exec.py --sftp-sync-dir ./mcp-web-stack /root/mcp-web-stack
```

**코드 (비밀값 제거)**

```python
#!/usr/bin/env python3
"""SSH helper for the primary moduai VM. Reads MODUAI_SSH_PRIVATE_KEY in memory only.

Usage:
  ssh_exec.py -c '<command>'          run command
  ssh_exec.py < script.sh             run script from stdin
  ssh_exec.py --put local remote      upload file via SFTP
  ssh_exec.py --get remote local      download file via SFTP
  ssh_exec.py --sftp-sync-dir localdir remotedir   upload tracked files (no .git)
Options: --timeout SECONDS (default 180)
"""
import io
import os
import sys
import select
import socket
import paramiko

HOST = os.environ.get("SSH_HOST", "")
PORT = int(os.environ.get("SSH_PORT", "22"))
USER = os.environ.get("SSH_USER", "root")


def load_key():
    raw = os.environ.get("MODUAI_SSH_KEY_B64")
    if raw:
        raw = raw.strip()
    else:
        raw = os.environ["MODUAI_SSH_PRIVATE_KEY"].strip()
    # Normalize literal \n if the secret stores escaped newlines
    if "\\n" in raw and "\n" not in raw:
        raw = raw.replace("\\r", "").replace("\\n", "\n")
    # Accept a base64-encoded PEM (single-line workaround for secret cards).
    # Strip BOM / non-ASCII / whitespace before decoding.
    if "-----BEGIN" not in raw:
        import base64
        try:
            clean = "".join(c for c in raw if ord(c) < 128 and not c.isspace())
            decoded = base64.b64decode(clean).decode("utf-8", "strict")
            if "-----BEGIN" in decoded:
                raw = decoded.strip()
        except Exception:
            pass
    if "-----BEGIN" in raw and "\n" not in raw and "-----END" in raw:
        # Single-line PEM with newlines lost: rewrap 64-char body lines
        import re
        m = re.match(r"(-----BEGIN [A-Z0-9 ]+-----)(.*)(-----END [A-Z0-9 ]+-----)$", raw)
        if m:
            body = m.group(2).strip()
            raw = m.group(1) + "\n" + "\n".join(body[i:i+64] for i in range(0, len(body), 64)) + "\n" + m.group(3) + "\n"
    errors = []
    for cls in (paramiko.Ed25519Key, paramiko.RSAKey, paramiko.ECDSAKey):
        try:
            return cls.from_private_key(io.StringIO(raw))
        except paramiko.PasswordRequiredException as e:
            raise SystemExit(f"KEY_PASSPHRASE_REQUIRED: {cls.__name__}: {e}")
        except Exception as e:  # noqa: BLE001
            errors.append(f"{cls.__name__}: {type(e).__name__}: {e}")
    raise SystemExit(f"KEY_LOAD_FAILED (len={len(raw)}, has_begin={'-----BEGIN' in raw}, has_end={'-----END' in raw}): " + " | ".join(errors))


def connect(timeout=30):
    if not HOST:
        raise SystemExit("SSH_HOST not set")
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    password = os.environ.get("MODUAI_SSH_PASSWORD")
    if password:
        client.connect(HOST, port=PORT, username=USER, password=password, timeout=timeout,
                       look_for_keys=False, allow_agent=False)
        return client
    key = load_key()
    client.connect(HOST, port=PORT, username=USER, pkey=key, timeout=timeout,
                   allow_agent=False, look_for_keys=False)
    return client


def run(client, command, timeout=120):
    chan = client.get_transport().open_session()
    chan.settimeout(timeout)
    chan.exec_command(command)
    out, err = [], []
    while True:
        r, _, _ = select.select([chan], [], [], 1.0)
        if chan in r:
            if chan.recv_ready():
                out.append(chan.recv(65536))
            if chan.recv_stderr_ready():
                err.append(chan.recv_stderr(65536))
            if chan.exit_status_ready() and not chan.recv_ready() and not chan.recv_stderr_ready():
                break
        elif chan.exit_status_ready():
            break
    chan.settimeout(None)
    try:
        code = chan.recv_exit_status()
    except Exception:
        code = -1
    sys.stdout.write(b"".join(out).decode("utf-8", "replace"))
    if err:
        sys.stderr.write(b"".join(err).decode("utf-8", "replace"))
    sys.stdout.flush()
    return code


def main():
    args = sys.argv[1:]
    timeout = 180
    if "--timeout" in args:
        i = args.index("--timeout")
        timeout = int(args[i + 1])
        del args[i:i + 2]
    client = connect()
    try:
        if args[:1] == ["--put"]:
            sftp = client.open_sftp()
            sftp.put(args[1], args[2])
            sftp.close()
            print(f"PUT_OK {args[1]} -> {args[2]}")
            sys.exit(0)
        if args[:1] == ["--get"]:
            sftp = client.open_sftp()
            sftp.get(args[1], args[2])
            sftp.close()
            print(f"GET_OK {args[1]} -> {args[2]}")
            sys.exit(0)
        if args[:1] == ["--sftp-sync-dir"]:
            import tarfile, tempfile
            localdir, remotedir = args[1], args[2]
            with tempfile.NamedTemporaryFile(suffix=".tar.gz", delete=False) as tf:
                tarpath = tf.name
            try:
                with tarfile.open(tarpath, "w:gz") as tar:
                    for root, dirs, files in os.walk(localdir):
                        dirs[:] = [d for d in dirs if d not in (".git", ".runtime", "node_modules")]
                        for f in files:
                            full = os.path.join(root, f)
                            rel = os.path.relpath(full, localdir)
                            if rel in (".env", "searxng/settings.yml"):
                                continue
                            tar.add(full, arcname=rel)
                sftp = client.open_sftp()
                sftp.put(tarpath, "/tmp/mcp-web-stack.tar.gz")
                sftp.close()
            finally:
                os.unlink(tarpath)
            rc = run(client, f"mkdir -p '{remotedir}' && tar -xzf /tmp/mcp-web-stack.tar.gz -C '{remotedir}' && rm -f /tmp/mcp-web-stack.tar.gz && echo SYNC_OK")
            sys.exit(rc)
        if args[:1] == ["-c"]:
            command = args[1]
        else:
            command = sys.stdin.read()
        # Run command inside a login shell via bash -s with stdin
        chan = client.get_transport().open_session()
        chan.settimeout(timeout)
        chan.exec_command("bash -s")
        chan.sendall(command.encode("utf-8"))
        chan.shutdown_write()
        out, err = [], []
        while True:
            r, _, _ = select.select([chan], [], [], 1.0)
            if chan in r:
                if chan.recv_ready():
                    out.append(chan.recv(65536))
                if chan.recv_stderr_ready():
                    err.append(chan.recv_stderr(65536))
                if chan.exit_status_ready() and not chan.recv_ready() and not chan.recv_stderr_ready():
                    break
            elif chan.exit_status_ready():
                break
        try:
            code = chan.recv_exit_status()
        except Exception:
            code = -1
        sys.stdout.write(b"".join(out).decode("utf-8", "replace"))
        if err:
            sys.stdout.write("\n--- STDERR ---\n")
            sys.stdout.write(b"".join(err).decode("utf-8", "replace"))
        print(f"\n[EXIT {code}]")
        sys.exit(code)
    finally:
        client.close()


if __name__ == "__main__":
    main()
```

**기대 출력**

```
$ ssh_exec.py -c 'whoami && uname -n'
root
<hostname>
[EXIT 0]
```

- `--sftp-sync-dir`는 `SYNC_OK`를 출력한다. `.git`·`.runtime`·`.env`·`searxng/settings.yml`은 tar에 넣지 않는다.
- 비밀번호 인증(`MODUAI_SSH_PASSWORD`)은 공개키를 등록하기 전 초기 1회에만 쓰고, 공개키(`auth_publickey`) 인증이 되는지 확인한 뒤에는 쓰지 않는다.

---

## 2. `gcp_ssh.py` — GCP 1-Gateway VM SSH/SFTP 헬퍼

**목적:** GCP VM에서 명령 실행·SFTP 전송·디렉터리 동기화를 한다. 키는 `MODUAI_SSH_KEY_B64`(base64 한 줄)만 받아 같은 방식으로 복원한다.

**입력:** `GCP_GATEWAY_SSH_HOST`(필수), `GCP_GATEWAY_SSH_USER`(필수), `GCP_GATEWAY_SSH_PORT`(기본 `22`), `MODUAI_SSH_KEY_B64`(필수), 선택 `--timeout`.

**사용 예**

```bash
export GCP_GATEWAY_SSH_HOST="<GCP_GATEWAY_SSH_HOST>"
export GCP_GATEWAY_SSH_USER="<GCP_GATEWAY_SSH_USER>"
export MODUAI_SSH_KEY_B64="<SSH 키 base64>"

.scratch/sshvenv/bin/python .scratch/gcp_ssh.py -c 'cat /etc/os-release && free -h'
.scratch/sshvenv/bin/python .scratch/gcp_ssh.py --sync-dir ./mcp-web-stack /home/<user>/mcp-web-stack
```

**코드 (비밀값 제거)**

```python
#!/usr/bin/env python3
"""SSH helper for the GCP one-gateway VM.
Reads MODUAI_SSH_KEY_B64 in memory only; never prints the key.

Usage:
  gcp_ssh.py -c '<command>'          run command via bash -s
  gcp_ssh.py < script.sh             run script from stdin
  gcp_ssh.py --put local remote      upload file via SFTP
  gcp_ssh.py --get remote local      download file via SFTP
  gcp_ssh.py --sync-dir localdir remotedir  upload dir (no .git/.env/settings.yml)
Options: --timeout SECONDS (default 180)
"""
import io
import os
import sys
import select
import base64
import re
import paramiko

HOST = os.environ.get("GCP_GATEWAY_SSH_HOST", "")
PORT = int(os.environ.get("GCP_GATEWAY_SSH_PORT", "22"))
USER = os.environ.get("GCP_GATEWAY_SSH_USER", "")


def load_key():
    raw = os.environ.get("MODUAI_SSH_KEY_B64")
    if not raw:
        raise SystemExit("MODUAI_SSH_KEY_B64 not set")
    raw = raw.strip()
    if "\\n" in raw and "\n" not in raw:
        raw = raw.replace("\\r", "").replace("\\n", "\n")
    if "-----BEGIN" not in raw:
        clean = "".join(c for c in raw if ord(c) < 128 and not c.isspace())
        try:
            decoded = base64.b64decode(clean).decode("utf-8", "strict")
            if "-----BEGIN" in decoded:
                raw = decoded.strip()
        except Exception:
            pass
    if "-----BEGIN" in raw and "\n" not in raw and "-----END" in raw:
        m = re.match(r"(-----BEGIN [A-Z0-9 ]+-----)(.*)(-----END [A-Z0-9 ]+-----)$", raw)
        if m:
            body = m.group(2).strip()
            raw = m.group(1) + "\n" + "\n".join(body[i:i+64] for i in range(0, len(body), 64)) + "\n" + m.group(3) + "\n"
    errors = []
    for cls in (paramiko.Ed25519Key, paramiko.RSAKey, paramiko.ECDSAKey):
        try:
            return cls.from_private_key(io.StringIO(raw))
        except paramiko.PasswordRequiredException as e:
            raise SystemExit(f"KEY_PASSPHRASE_REQUIRED: {cls.__name__}: {e}")
        except Exception as e:  # noqa: BLE001
            errors.append(f"{cls.__name__}: {type(e).__name__}")
    raise SystemExit("KEY_LOAD_FAILED: " + " | ".join(errors))


def connect(timeout=30):
    if not HOST or not USER:
        raise SystemExit("GCP_GATEWAY_SSH_HOST / GCP_GATEWAY_SSH_USER not set")
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    key = load_key()
    client.connect(HOST, port=PORT, username=USER, pkey=key, timeout=timeout,
                   allow_agent=False, look_for_keys=False)
    return client


def run(client, command, timeout=180):
    chan = client.get_transport().open_session()
    chan.settimeout(timeout)
    chan.exec_command("bash -s")
    chan.sendall(command.encode("utf-8"))
    chan.shutdown_write()
    out, err = [], []
    while True:
        r, _, _ = select.select([chan], [], [], 1.0)
        if chan in r:
            if chan.recv_ready():
                out.append(chan.recv(65536))
            if chan.recv_stderr_ready():
                err.append(chan.recv_stderr(65536))
            if chan.exit_status_ready() and not chan.recv_ready() and not chan.recv_stderr_ready():
                break
        elif chan.exit_status_ready():
            break
    try:
        code = chan.recv_exit_status()
    except Exception:
        code = -1
    sys.stdout.write(b"".join(out).decode("utf-8", "replace"))
    if err:
        sys.stderr.write(b"".join(err).decode("utf-8", "replace"))
    sys.stdout.flush()
    return code


def main():
    args = sys.argv[1:]
    timeout = 180
    if "--timeout" in args:
        i = args.index("--timeout")
        timeout = int(args[i + 1])
        del args[i:i + 2]
    client = connect()
    try:
        if args[:1] == ["--put"]:
            sftp = client.open_sftp()
            sftp.put(args[1], args[2])
            sftp.close()
            print(f"PUT_OK {args[1]} -> {args[2]}")
            sys.exit(0)
        if args[:1] == ["--get"]:
            sftp = client.open_sftp()
            sftp.get(args[1], args[2])
            sftp.close()
            print(f"GET_OK {args[1]} -> {args[2]}")
            sys.exit(0)
        if args[:1] == ["--sync-dir"]:
            import tarfile, tempfile
            localdir, remotedir = args[1], args[2]
            with tempfile.NamedTemporaryFile(suffix=".tar.gz", delete=False) as tf:
                tarpath = tf.name
            try:
                with tarfile.open(tarpath, "w:gz") as tar:
                    for root, dirs, files in os.walk(localdir):
                        dirs[:] = [d for d in dirs if d not in (".git", ".runtime", "node_modules")]
                        for f in files:
                            full = os.path.join(root, f)
                            rel = os.path.relpath(full, localdir)
                            if rel in (".env", "searxng/settings.yml"):
                                continue
                            tar.add(full, arcname=rel)
                sftp = client.open_sftp()
                sftp.put(tarpath, "/tmp/mcp-web-stack.tar.gz")
                sftp.close()
            finally:
                os.unlink(tarpath)
            rc = run(client, f"mkdir -p '{remotedir}' && tar -xzf /tmp/mcp-web-stack.tar.gz -C '{remotedir}' && rm -f /tmp/mcp-web-stack.tar.gz && echo SYNC_OK")
            sys.exit(rc)
        if args[:1] == ["-c"]:
            command = args[1]
        else:
            command = sys.stdin.read()
        rc = run(client, command, timeout=timeout)
        print(f"\n[EXIT {rc}]")
        sys.exit(rc)
    finally:
        client.close()


if __name__ == "__main__":
    main()
```

**기대 출력**

```
$ gcp_ssh.py -c 'hostname && free -h'
<hostname>
               total        used        free      shared  buff/cache   available
Mem:           1.9Gi       1.2Gi        77Mi       4.2Mi       862Mi       752Mi
Swap:          4.0Gi       192Mi       3.8Gi
[EXIT 0]
```

- `.git`을 함께 올려야 CI `git pull --ff-only`가 동작한다면, 비밀이 없는 clean `.git` 메타데이터를 별도로 올리는 방법을 쓴다(03 모듈). 이 헬퍼의 `--sync-dir`는 `.git`을 제외한다.

---

## 3. `gcp_token_pipe.py` — 원격 `.env`에서 토큰 값만 stdout으로

**목적:** GCP VM의 `.env`에서 지정한 키(기본 `MCP_BEARER_TOKEN`)의 값만 읽어 **표준출력으로만** 내보낸다. 셸 파이프로 vault 같은 비밀값 저장소에 바로 넣기 위한 용도다. 오류는 stderr, 값은 파일·로그에 남지 않는다. 길이·공백 형태를 검사해 이상하면 출력 없이 종료한다.

**입력:** 인자 1(선택, 키 이름, 기본 `MCP_BEARER_TOKEN`), `MODUAI_SSH_KEY_B64`, `GCP_GATEWAY_SSH_HOST`, `GCP_GATEWAY_SSH_USER`, `GCP_GATEWAY_SSH_PORT`(선택), `GCP_REMOTE_ENV`(선택, 기본 `/home/${GCP_GATEWAY_SSH_USER}/mcp-web-stack/.env`).

**사용 예**

```bash
export MODUAI_SSH_KEY_B64="<SSH 키 base64>"
export GCP_GATEWAY_SSH_HOST="<GCP_GATEWAY_SSH_HOST>"
export GCP_GATEWAY_SSH_USER="<GCP_GATEWAY_SSH_USER>"

.scratch/sshvenv/bin/python .scratch/gcp_token_pipe.py MCP_BEARER_TOKEN \
  | vault add-secret MCP_BEARER_TOKEN --label 'mcp-web-stack Bearer token (GCP 1-Gateway VM)'
```

**코드 (비밀값 제거)**

```python
#!/usr/bin/env python3
"""Read MCP_BEARER_TOKEN from the GCP VM .env and write ONLY its value to stdout.
Intended to be piped directly into `vault add-secret MCP_BEARER_TOKEN`.
Errors go to stderr; the value never enters logs or files.
"""
import os
import sys
import importlib.util

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("gcp_ssh", os.path.join(HERE, "gcp_ssh.py"))
gcp_ssh = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gcp_ssh)

KEY = sys.argv[1] if len(sys.argv) > 1 else "MCP_BEARER_TOKEN"
REMOTE_ENV = os.environ.get(
    "GCP_REMOTE_ENV",
    f"/home/{os.environ.get('GCP_GATEWAY_SSH_USER', '')}/mcp-web-stack/.env",
)

client = gcp_ssh.connect()
try:
    chan = client.get_transport().open_session()
    chan.exec_command(f"grep -E '^{KEY}=' {REMOTE_ENV} | tail -n 1 | cut -d= -f2- | tr -d '\\r\\n'")
    data = b""
    while True:
        chunk = chan.recv(4096)
        if not chunk:
            break
        data += chunk
    code = chan.recv_exit_status()
    if code != 0:
        raise SystemExit(f"remote read failed: exit={code}")
    tok = data.decode().strip()
    if not tok or len(tok) < 32 or any(c.isspace() for c in tok):
        raise SystemExit("unexpected token shape")
    sys.stdout.write(tok)
    sys.stdout.flush()
finally:
    client.close()
```

**기대 출력**

- 표준출력: 토큰 값만(길이 64 hex 등 32자 이상, 공백 없음). 화면에 출력하지 말고 파이프로만 넘긴다.
- 파이프를 끊고 단독 실행해 성공하면 토큰이 그대로 화면에 찍히므로 단독 실행은 피한다. 검증은 `| wc -c`처럼 길이만 본다.
- 실패 시 stderr: `remote read failed: exit=…` 또는 `unexpected token shape`, 종료 코드 비0.

---

## 4. `verify_crawl4ai.py` — 1차 VM 외부 HTTPS 검증

**목적:** 1차 VM(모두의AI실험실)의 Quick Tunnel HTTPS 엔드포인트를 외부에서 검증한다. Bearer 토큰은 VM에 SSH로 붙어 `/root/mcp-web-stack/.env`에서 **메모리로만** 읽는다(명령줄·파일·출력에 남기지 않음). 07 모듈의 검증 1~6과 `/crawl4ai/md` Bearer 호출을 수행한다.

**입력:** `MCP_BASE_URL`(기본값 없음), `SSH_HOST`, `SSH_USER`(기본 `root`), `SSH_PORT`, `MODUAI_SSH_KEY_B64`(또는 `MODUAI_SSH_PRIVATE_KEY`/`MODUAI_SSH_PASSWORD`), `MODUAI_REMOTE_ENV`(기본 `/root/mcp-web-stack/.env`). 같은 폴더의 `ssh_exec.py`를 불러 쓴다.

**사용 예**

```bash
export MCP_BASE_URL="https://<random>.trycloudflare.com"
export SSH_HOST="<SSH_HOST>"
export SSH_USER="<SSH_USER>"
export MODUAI_SSH_KEY_B64="<SSH 키 base64>"

.scratch/sshvenv/bin/python .scratch/verify_crawl4ai.py
```

**코드 (비밀값 제거)**

```python
#!/usr/bin/env python3
"""External HTTPS verification for mcp-web-stack with Crawl4AI enabled.
Token read from VM .env over SSH into memory only; never printed.
"""
import importlib.util
import json
import os
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("ssh_exec", os.path.join(HERE, "ssh_exec.py"))
ssh_exec = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ssh_exec)

BASE = os.environ.get("MCP_BASE_URL", "").rstrip("/")
if not BASE:
    raise SystemExit("MCP_BASE_URL not set")
REMOTE_ENV = os.environ.get("MODUAI_REMOTE_ENV", "/root/mcp-web-stack/.env")


def fetch_token():
    client = ssh_exec.connect()
    try:
        chan = client.get_transport().open_session()
        chan.exec_command(f"grep -E '^MCP_BEARER_TOKEN=' {REMOTE_ENV} | tail -n1 | cut -d= -f2- | tr -d '\\r\\n'")
        data = b""
        while True:
            chunk = chan.recv(4096)
            if not chunk:
                break
            data += chunk
        if chan.recv_exit_status() != 0:
            raise SystemExit("remote_token_cmd_failed")
        tok = data.decode().strip()
        assert tok and len(tok) >= 32 and " " not in tok, "bad token shape"
        return tok
    finally:
        client.close()


TOKEN = fetch_token()


def req(path, payload=None, session=None, auth=True, method=None, headers_extra=None):
    headers = {"Accept": "application/json, text/event-stream"}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    if auth:
        headers["Authorization"] = "Bearer " + TOKEN
    if session:
        headers["Mcp-Session-Id"] = session
    if headers_extra:
        headers.update(headers_extra)
    data = json.dumps(payload).encode() if payload is not None else None
    method = method or ("POST" if payload is not None else "GET")
    r = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(r, timeout=90) as resp:
            body = resp.read().decode("utf-8", "replace")
            return resp.status, dict(resp.headers), body
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read().decode("utf-8", "replace")[:400]


# 1. /health
st, _, body = req("/health", auth=False)
print("GET /health ->", st, "|", body[:120].replace("\n", " "))

# 2. /mcp no auth
st, _, body = req("/mcp", {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}, auth=False)
print("POST /mcp (no auth) ->", st, "|", body[:100].replace("\n", " "))

# 3. /crawl4ai/md no auth
st, _, body = req("/crawl4ai/md", {"url": "https://example.com"}, auth=False)
print("POST /crawl4ai/md (no auth) ->", st, "|", body[:100].replace("\n", " "))

# 4. /mcp initialize with bearer
st, hdrs, body = req("/mcp", {
    "jsonrpc": "2.0", "id": 1, "method": "initialize",
    "params": {"protocolVersion": "2025-06-18", "capabilities": {},
               "clientInfo": {"name": "verify-crawl4ai", "version": "0.1"}}
})
session = None
for k, v in hdrs.items():
    if k.lower() == "mcp-session-id":
        session = v
print("POST /mcp initialize (Bearer) ->", st, "| session:", bool(session))
try:
    j = json.loads(body)
    res = j.get("result", {})
    print("  serverInfo:", res.get("serverInfo"), "protocolVersion:", res.get("protocolVersion"))
except Exception:
    print("  body:", body[:200])

req("/mcp", {"jsonrpc": "2.0", "method": "notifications/initialized"}, session=session)

# 5. tools/list and call search
st, _, body = req("/mcp", {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}, session=session)
print("POST /mcp tools/list ->", st)
search_tool = None
try:
    tools = json.loads(body).get("result", {}).get("tools", [])
    print("  tools:", [t.get("name") for t in tools])
    for t in tools:
        if "search" in (t.get("name") or "").lower():
            search_tool = t
            break
except Exception as e:
    print("  parse error:", e, body[:200])

if search_tool:
    props = (search_tool.get("inputSchema") or {}).get("properties") or {}
    args = {"query": "OpenAI official website"} if "query" in props else {"q": "OpenAI official website"}
    st, _, body = req("/mcp", {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                               "params": {"name": search_tool["name"], "arguments": args}}, session=session)
    print("POST /mcp tools/call", search_tool["name"], "->", st)
    try:
        j = json.loads(body)
        if "error" in j:
            print("  ERROR:", json.dumps(j["error"])[:250])
        else:
            res = j.get("result", {})
            content = res.get("content") or []
            text = content[0].get("text", "") if content else ""
            print("  isError:", res.get("isError"), "content_items:", len(content), "text_len:", len(text))
            print("  preview:", text[:320].replace("\n", " | "))
    except Exception as e:
        print("  parse error:", e, body[:200])

# 6. /crawl4ai/md with bearer + example.com
st, _, body = req("/crawl4ai/md", {"url": "https://example.com"})
print("POST /crawl4ai/md (Bearer, example.com) ->", st)
print("  content-type-ish len:", len(body))
low = body.lower()
print("  has 'Example Domain':", "example domain" in low, "| has markdown heading '#':", "#" in body)
print("  preview:", body[:500].replace("\n", " | "))
```

**기대 출력 (실측)**

```
GET /health -> 200 | ok
POST /mcp (no auth) -> 401 | 401 Unauthorized
POST /crawl4ai/md (no auth) -> 401 | 401 Unauthorized
POST /mcp initialize (Bearer) -> 200 | session: True
  serverInfo: {'name': 'Web Crawler & Search', 'version': '4.2.10'} protocolVersion: 2025-06-18
POST /mcp tools/list -> 200
  tools: ['crawl', 'crawl_site', 'search']
POST /mcp tools/call search -> 200
  isError: False content_items: 1 text_len: 3...
  preview: ...
POST /crawl4ai/md (Bearer, example.com) -> 200
  ...
```

- 토큰은 출력되지 않는다. `bad token shape`면 VM `.env`의 값을 확인한다(값을 출력하지 말고 형식만).
- 이 스크립트를 다른 호스트에 쓰려면 `fetch_token()`의 원격 `.env` 이름·경로와 헤더 이름을 그 호스트에 맞게 바꾼다. 또는 `scaffold.sh --modules verify`를 환경변수 토큰으로 쓴다.

---

## 5. `gcp_verify_mcp.py` — GCP 1-Gateway VM 외부 HTTPS 검증

**목적:** GCP 1-Gateway VM의 Quick Tunnel HTTPS 엔드포인트를 환경변수의 토큰으로 검증한다. 토큰은 vault의 `MCP_BEARER_TOKEN`을 환경변수로 주입한 것을 그대로 쓴다(출력 안 함). `tools/call search`의 인자 스키마가 `required`를 요구하면 기본값·타입을 채워 넣는다.

**입력:** `MCP_BASE_URL`(필수, `trycloudflare.com` 도메인이어야 함), `MCP_BEARER_TOKEN`(필수), `CRAWL4AI_TEST_URL`(선택, 기본 `https://example.com`).

**사용 예**

```bash
export MCP_BASE_URL="https://<random>.trycloudflare.com"
export MCP_BEARER_TOKEN="<MCP Bearer 토큰>"

python3 .scratch/gcp_verify_mcp.py
```

**코드 (비밀값 제거)**

```python
#!/usr/bin/env python3
"""External HTTPS verification of the GCP one-gateway mcp-web-stack deployment.

Reads the Bearer token from env MCP_BEARER_TOKEN (vault named secret; never printed)
and BASE URL from env MCP_BASE_URL (e.g. https://xxxx.trycloudflare.com).
"""
import json
import os
import sys
import urllib.request
import urllib.error

BASE = os.environ.get("MCP_BASE_URL", "").rstrip("/")
TOKEN = os.environ.get("MCP_BEARER_TOKEN", "")
if not BASE or "trycloudflare.com" not in BASE:
    raise SystemExit("MCP_BASE_URL must be the trycloudflare URL")
if not TOKEN:
    raise SystemExit("MCP_BEARER_TOKEN env missing")


def req(method, path, payload=None, session=None, auth=True, accept="application/json, text/event-stream", timeout=120):
    headers = {"Accept": accept}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    if auth:
        headers["Authorization"] = "Bearer " + TOKEN
    if session:
        headers["Mcp-Session-Id"] = session
    data = json.dumps(payload).encode() if payload is not None else None
    r = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in e.headers.items()}, e.read().decode("utf-8", "replace")


results = {}

# 1) /health no auth -> 200
st, h, body = req("GET", "/health", auth=False, accept="*/*")
print(f"[health] status={st} body={body.strip()[:60]!r}")
results["health"] = st

# 2) unauthenticated POST /mcp -> 401
st, h, body = req("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}, auth=False)
print(f"[mcp_noauth] status={st} body={body.strip()[:60]!r}")
results["mcp_noauth"] = st

# 3) authenticated initialize
st, h, body = req("POST", "/mcp", {
    "jsonrpc": "2.0", "id": 1, "method": "initialize",
    "params": {"protocolVersion": "2025-06-18", "capabilities": {},
               "clientInfo": {"name": "gcp-verify", "version": "0.1"}}})
print(f"[mcp_initialize] status={st}")
results["mcp_initialize"] = st
session = h.get("mcp-session-id")
print("session_header_present:", bool(session))
try:
    j = json.loads(body)
    res = j.get("result", {})
    print("server_info:", res.get("serverInfo"), "protocolVersion:", res.get("protocolVersion"))
except Exception:
    print("initialize body (300):", body[:300])

# 4) notifications/initialized
st, _, body = req("POST", "/mcp", {"jsonrpc": "2.0", "method": "notifications/initialized"}, session=session)
print(f"[mcp_initialized_notify] status={st}")

# 5) tools/list
st, _, body = req("POST", "/mcp", {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}, session=session)
print(f"[mcp_tools_list] status={st}")
results["mcp_tools_list"] = st
tools = []
try:
    j = json.loads(body)
    tools = j.get("result", {}).get("tools", [])
    print("tool_names:", [t.get("name") for t in tools])
except Exception as e:
    print("tools/list parse error:", e, body[:300])

# 6) tools/call search
search_tool = next((t for t in tools if "search" in (t.get("name") or "").lower()), None)
if search_tool:
    props = (search_tool.get("inputSchema") or {}).get("properties") or {}
    args = {}
    for k in ("query", "q"):
        if k in props:
            args[k] = "OpenAI official website"
            break
    for k in (search_tool.get("inputSchema") or {}).get("required") or []:
        if k not in args:
            p = props.get(k) or {}
            if "default" in p:
                args[k] = p["default"]
            elif p.get("type") == "integer":
                args[k] = 3
            elif p.get("type") == "boolean":
                args[k] = False
    if not args:
        args["query"] = "OpenAI official website"
    st, _, body = req("POST", "/mcp", {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                      "params": {"name": search_tool["name"], "arguments": args}}, session=session)
    print(f"[mcp_tools_call {search_tool['name']}] status={st} args={json.dumps(args, ensure_ascii=False)}")
    results["mcp_search"] = st
    try:
        j = json.loads(body)
        if "error" in j:
            print("search error:", json.dumps(j["error"], ensure_ascii=False)[:300])
        else:
            res = j.get("result", {})
            content = res.get("content") or []
            text = content[0].get("text", "") if content else ""
            print("isError:", res.get("isError"), "content_items:", len(content), "text_len:", len(text))
            print("search result preview:", text[:700].replace("\n", " | "))
    except Exception as e:
        print("search parse error:", e, body[:300])
else:
    print("no search tool found")

# 7) Crawl4AI REST /crawl4ai/md with Bearer
c4 = os.environ.get("CRAWL4AI_TEST_URL", "https://example.com")
st, h, body = req("POST", "/crawl4ai/md", {"url": c4}, session=None)
print(f"[crawl4ai_md] status={st} bytes={len(body)} content_type={h.get('content-type')}")
results["crawl4ai_md"] = st
print("crawl4ai_md preview:", body[:400].replace("\n", " | "))

# 8) Crawl4AI no-auth check
st, h, body = req("POST", "/crawl4ai/md", {"url": c4}, auth=False)
print(f"[crawl4ai_md_noauth] status={st}")
results["crawl4ai_noauth"] = st

print("SUMMARY:", json.dumps(results))
```

**기대 출력 (실측)**

```
[health] status=200 body='ok'
[mcp_noauth] status=401 body='401 Unauthorized'
[mcp_initialize] status=200
session_header_present: True
server_info: {'name': 'Web Crawler & Search', 'version': '4.2.10'} protocolVersion: 2025-06-18
[mcp_initialized_notify] status=202
[mcp_tools_list] status=200
tool_names: ['crawl', 'crawl_site', 'search']
[mcp_tools_call search] status=200 args={"query": "OpenAI official website"}
isError: False content_items: 1 text_len: 3...
search result preview: ... number_of_results: 10 ...
[crawl4ai_md] status=200 bytes=... content_type=application/json
crawl4ai_md preview: {"url": "https://example.com", "filter": "raw", "success": true, ...}
[crawl4ai_md_noauth] status=401
SUMMARY: {"health": 200, "mcp_noauth": 401, "mcp_initialize": 200, "mcp_tools_list": 200, "mcp_search": 200, "crawl4ai_md": 200, "crawl4ai_noauth": 401}
```

---

## 6. `moduai_pubkey.py` — SSH 공개키·지문 추출

**목적:** 환경변수 `MODUAI_SSH_KEY_B64`(base64 한 줄)를 메모리에서 복원해 **OpenSSH 공개키 한 줄**(`ssh-rsa AAAA…`)과 SHA256·MD5 지문을 출력한다. 개인키는 출력하지 않는다. VM의 `authorized_keys` 등록, GCP 메타데이터 `ssh-keys` 등록, 지문 대조에 쓴다.

**입력:** `MODUAI_SSH_KEY_B64`(필수).

> **한계:** RSA 키 전용이다. 코드가 `paramiko.RSAKey.from_private_key`만 시도하므로 Ed25519·ECDSA 키에서는 실패한다. 다른 키 형식은 `paramiko.Ed25519Key`/`ECDSAKey` 분기를 추가하거나 `ssh-keygen -y -f <개인키>`를 쓴다.

**사용 예**

```bash
export MODUAI_SSH_KEY_B64="<SSH 키 base64>"

# 공개키 한 줄을 변수에 (화면에 찍지 않으려면 바로 파이프)
PUBKEY_LINE="$(.scratch/sshvenv/bin/python .scratch/moduai_pubkey.py | sed -n 's/^PUBKEY_LINE=//p')"
# 지문만 보기
.scratch/sshvenv/bin/python .scratch/moduai_pubkey.py | grep -E '^(PUBKEY_TYPE|BITS|SHA256_FP|MD5_FP)='
```

**코드 (비밀값 제거)**

```python
#!/usr/bin/env python3
"""Extract OpenSSH public key line + fingerprint from MODUAI_SSH_KEY_B64 (in memory only)."""
import base64
import hashlib
import io
import os
import re
import sys

import paramiko


def main():
    raw = os.environ.get("MODUAI_SSH_KEY_B64")
    if not raw:
        sys.exit("MODUAI_SSH_KEY_B64 is empty")
    # strip BOM and surrounding whitespace
    raw = raw.replace("\ufeff", "").strip()
    if "-----BEGIN" not in raw:
        clean = "".join(c for c in raw if ord(c) < 128 and not c.isspace())
        decoded = base64.b64decode(clean).decode("utf-8-sig")
        raw = decoded.replace("\ufeff", "").strip()
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    if "\n" not in raw and "-----BEGIN" in raw and "-----END" in raw:
        m = re.match(r"(-----BEGIN [A-Z0-9 ]+-----)(.*)(-----END [A-Z0-9 ]+-----)$", raw)
        if m:
            body = m.group(2).strip()
            raw = (m.group(1) + "\n" + "\n".join(body[i:i + 64] for i in range(0, len(body), 64))
                   + "\n" + m.group(3) + "\n")
    # RSA 전용: Ed25519/ECDSA 키는 별도 클래스 분기가 필요하다
    key = paramiko.RSAKey.from_private_key(io.StringIO(raw))
    pub_line = f"{key.get_name()} {key.get_base64()}"
    blob = base64.b64decode(key.get_base64())
    sha256_fp = "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")
    md5_fp = hashlib.md5(blob).hexdigest()
    md5_fp = ":".join(md5_fp[i:i + 2] for i in range(0, len(md5_fp), 2))
    print("PUBKEY_LINE=" + pub_line)
    print("PUBKEY_TYPE=" + key.get_name())
    print("BITS=" + str(key.get_bits()))
    print("SHA256_FP=" + sha256_fp)
    print("MD5_FP=" + md5_fp)


if __name__ == "__main__":
    main()
```

**기대 출력**

```
PUBKEY_LINE=ssh-rsa AAAA... (공개키 한 줄)
PUBKEY_TYPE=ssh-rsa
BITS=3072
SHA256_FP=SHA256:...
MD5_FP=...
```

- 이 실습 키는 RSA 3072비트였다. 실제 지문·공개키 값은 TIL에 적지 않는다. VM의 `authorized_keys`와 대조할 때는 원격에서 `ssh-keygen -lf ~/.ssh/authorized_keys`로 확인한다.

---

## 공통 보안 메모

- 위 코드는 모두 `stdout`에 비밀값을 쓰지 않는다. 유일한 예외는 `gcp_token_pipe.py`가 설계상 토큰 값만 stdout으로 내보내는 것인데, 반드시 파이프의 왼쪽(`| vault add-secret …`)으로만 쓴다.
- SSH 호스트 키 검증: 보조 스크립트의 `paramiko.AutoAddPolicy()`는 처음 보는 호스트 키를 받아들인다. CI 워크플로(`deploy.yml`)는 반대로 `ssh-keyscan` + `StrictHostKeyChecking=yes`로 고정한다. 대화형 점검에는 편하지만, 운영에서 호스트 키가 바뀐 경우를 탐지하려면 `known_hosts` 비교를 추가한다.
- 임시 파일: 검증용 `/tmp` 파일에는 토큰을 쓰지 않는다. `scaffold.sh`의 verify 모드는 본문·헤더만 임시 파일에 쓰고 종료 시 지운다.

[← 이전: 07-verify.md](07-verify.md) · [진입점 README](README.md)
