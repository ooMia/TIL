#!/usr/bin/env bash
# T4 오프라인 계약 테스트 실행 래퍼.
# 사용: bash ai/tests/contracts/run.sh
# 종료 코드: 0 모두 통과, 1 실패 있음, 2 준비 실패(python3 없음 등)
set -uo pipefail

here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]:-$0}")" && pwd)"
command -v python3 >/dev/null 2>&1 || { printf '준비 실패: python3 가 필요하다\n' >&2; exit 2; }
exec python3 -B "$here/run.py" "$@"
