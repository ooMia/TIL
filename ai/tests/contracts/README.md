# ai/tests/contracts — T4 오프라인 계약 테스트

`ooMia/TIL` Issue #31(T4) 설계 정본 `drafts/track4-offline-contract-tests.md`의
**공통 6계약(K-1~K-6) × 18묶음 = 75검사**와 **옵션 B(비지원 OS 즉시 실패) 4항목 × 7묶음 = 28검사**를
실행하는 오프라인 계약 테스트다.

## 실행

```bash
bash ai/tests/contracts/run.sh
# 또는
python3 ai/tests/contracts/run.py
```

종료 코드: `0` 모두 통과(예상 실패 포함), `1` 실패 있음, `2` 준비 실패.
기존 `ai/tests/run.sh`(41검사)는 그대로 두었고 이 폴더와 겹치지 않는다.

## 구성

| 파일 | 역할 |
| --- | --- |
| `harness.py` | 격리 샌드박스·loopback HTTP 대역·PATH shim·스냅샷·canary 도우미 |
| `guard/sitecustomize.py` | 자식 Python 프로세스 감사 훅: 비-loopback `socket.connect`/`getaddrinfo` 차단·기록 |
| `support/io_helper.py` | `--save-cmd`/`--read-cmd` 대역(파일 입출력) |
| `support/fake_ssh.py` | `--ssh-cmd` 대역(원격 stdin 기록 + 현재 인터프리터 실행) |
| `matrix.py` | 설계 §5·§6 매트릭스 선언(계약 75건·옵션 B 28검사) |
| `test_offline_guard.py` | 오프라인 가드 자체 시험(7) |
| `test_k_contracts.py` | 18묶음 × K-1~K-6 = 75검사 |
| `test_option_b.py` | 옵션 B 7묶음 × B-1~B-4 = 28검사 |
| `test_design_gaps.py` | 설계 §3·D-T4-1 보완 대상(4, 그중 2건 expectedFailure) |
| `test_matrix.py` | 선언과 테스트 클래스 수 대조(4) |

## 계약 집계 (설계 §5)

| 계약 | 뜻 | 검사 수 |
| --- | --- | :---: |
| K-1 | 정상 경로·`--help` → 0 | 15 |
| K-2 | 사용법·입력·전제 조건 오류 → 2 | 7 |
| K-3 | 비밀값 비노출 — canary 가 stdout·stderr·생성 파일에 0회 | 18 |
| K-4 | 대역 주입 — 인자·env·PATH shim·임시 폴더·loopback HTTP | 18 |
| K-5 | 부작용 0 — 드라이런 파일 스냅샷 동일 | 6 |
| K-6 | 오류 분류 — 부정 fixture 1, 잘못된 입력 2, JSON schema | 11 |
| 합계 | | **75** |

문서 전용 3묶음(`agent-collab-poc`, `canvas-core-mcp`, `mcp-web-ui-and-cf-tunnel`)은 K-3·K-4를
정적 검사로 둔다.

## 오프라인 보장 (설계 §8, D-T4-3)

- **허용 범위:** loopback(`127.0.0.1`·`::1`·`localhost`) HTTP 대역과 AF_UNIX 경로만 허용한다.
- **프록시 고정:** 모든 facade 자식 프로세스에 `HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY=http://127.0.0.1:9`
  (닫힌 loopback 포트), `NO_PROXY=127.0.0.1,localhost,::1` 을 준다.
- **감사 훅:** `guard/sitecustomize.py` 가 자식 Python 프로세스의 비-loopback `socket.connect`·
  `socket.getaddrinfo` 를 차단하고 `T4_EGRESS_LOG` 에 기록한다.
- **PATH shim:** 원격·호스트 명령(`ssh`·`gh`·`gcloud`·`docker`·`curl`·`df`·`free`·`uname` 등)은
  `shimbin` 의 shim 이 대체하고 호출을 `T4_CALL_LOG` 에 기록한다.
- **통과 판정:** 모든 테스트가 끝날 때 egress 로그가 비어 있고(`ContractTestCase.tearDown`),
  `test_offline_guard.py` 의 가드 자체 시험이 통과해야 한다.
- 계약 테스트 소스의 URL 호스트는 loopback·문서용 예약 도메인·RFC 5737 테스트 대역·
  fixture 문자열(`github.com`)만 허용한다(정적 검사).

## 옵션 B 현황 (설계 §6)

7묶음 모두 준수하며 28검사가 모두 통과한다. 가드가 사라지거나 첫 부작용 뒤로 밀리면 실패한다.

| 묶음 | 지원 환경 | 비지원 환경에서 |
| --- | --- | --- |
| `tts-voice-spec` | `ffmpeg`·`ffprobe` 설치 | 도구 부재 → 2 |
| `agent-bus` | `agent-bus-ops.sh` 는 Linux, `daily-backup.ps1` 은 Windows | 3 (ps1 은 정적 검사) |
| `docker-windows-config` | Windows | 3 |
| `gcp-finops` | Linux | 3 |
| `windows-cloud-bootstrap` | Windows | 3 (ps1 정적 검사) |
| `mcp-web-stack` | Linux | 3 |
| `one-gateway-recovery` | Linux(`validate_gateway.py` 는 `bash` 도 필요) | 3 |

`docker-windows-config` 의 K 계약은 Linux 에서 본문을 검사하려고 환경변수 `DWC_PLATFORM_OVERRIDE=win32` 를
주입한다. 옵션 B 검사는 주입 없이 가드 자체를 본다.

전체 118검사: 통과 116, 예상 실패 2(아래 두 항목).

## 설계와 다른 지점 (보완 대상 표식, `test_design_gaps.py`)

- `docker-windows-config`: 파일 쓰기 오류 종료 코드 3 → D-T4-1 은 1 로 흡수 예정. 이 검사는 OS 판정을
  주입하지 않아 지금은 쓰기 오류가 아니라 OS 가드에서 먼저 멈춘다. 보완할 때 주입을 함께 넣어야
  "unexpected success" 로 드러난다.
- `gcp-finops`: `free` 부재 시 경고+0 → §3 은 전제 조건 오류 2.

보완된 2건(`mcp-web-stack` 옵션 값 누락 → 2, `one-gateway-recovery` `bash` 부재 → 3)은 표식 없이 회귀를 막는다.

## 확인 안 함

- Windows·macOS 에서 실행하지 않았다. 하네스는 POSIX(Linux·macOS) 전제다.
- 이 환경에 `pwsh`·`nu`·`docker`·`gcloud` 가 없어 `.ps1`·`.nu` 실행은 정적 계약으로만 검사했다.
- CI 진입점(`ai/tests/run.sh`, `.github/workflows/til-verify.yaml`)은 이 PR에서 바꾸지 않았다.
  기존 41검사는 그대로이며, `run.sh` 가 이 계약 테스트를 호출하도록 넓히는 일은
  Windows 러너 실측 뒤 후속으로 둔다(설계 §7).
