#!/usr/bin/env bash
# grow-root-disk.sh 를 가짜 sysfs·디스크·명령으로 시험한다. 실제 디스크는 건드리지 않는다.
# 사용: bash test-grow-root-disk.sh    종료 코드: 0 모두 통과, 1 실패 있음, 2 준비 실패
set -uo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
target="$here/grow-root-disk.sh"
tmp="$(mktemp -d)" && [ -d "$tmp" ] || { echo "준비 실패" >&2; exit 2; }
trap 'rm -rf -- "$tmp"' EXIT
pass=0
fail=0
ok() {
  if [ "$2" = "$3" ]; then
    pass=$((pass + 1))
  else
    fail=$((fail + 1))
    printf '실패: %s (기대 %s, 실제 %s)\n' "$1" "$2" "$3"
    sed 's/^/  | /' "$tmp/out"
  fi
}
stub() { printf '#!/usr/bin/env bash\n%s\n' "$2" >"$tmp/bin/$1"; chmod +x "$tmp/bin/$1"; }

setup() {
  rm -rf -- "$tmp/bin" "$tmp/sys" "$tmp/dev" "$tmp/gpt.bin"
  mkdir -p "$tmp/bin" "$tmp/dev" "$tmp/sys/sda/queue" "$tmp/sys/sda1" "$tmp/sys/sda15"
  echo 104857600 >"$tmp/sys/sda/size"
  echo 512 >"$tmp/sys/sda/queue/logical_block_size"
  echo 1 >"$tmp/sys/sda1/partition"; echo 262144 >"$tmp/sys/sda1/start"; echo 62650369 >"$tmp/sys/sda1/size"
  echo 15 >"$tmp/sys/sda15/partition"; echo 8192 >"$tmp/sys/sda15/start"; echo 253952 >"$tmp/sys/sda15/size"
  { head -c 512 /dev/zero; printf 'EFI PART'; head -c 20000 /dev/zero; } >"$tmp/dev/sda"
  : >"$tmp/calls"
  export T="$tmp" GROW_SYS="$tmp/sys" GROW_DEV="$tmp/dev"
  stub findmnt 'case "$*" in *SOURCE*) echo /dev/sda1 ;; *) echo "${FS:-ext4}" ;; esac'
  stub lsblk 'case "$*" in *PKNAME*) echo sda ;; *) printf "sda disk\nsda1 part\nsda15 part\n" ;; esac'
  stub id 'echo "${FAKE_UID:-0}"'
  stub sleep ':'
  stub df 'echo df'
  stub resize2fs 'echo "resize2fs $*" >>"$T/calls"'
  # 실제 parted 처럼 Yes 와 100% 를 차례로 받아야만 파티션을 넓힌다.
  stub parted 'echo "parted $*" >>"$T/calls"
case "$*" in
  *resizepart*)
    read -r a; read -r b
    [ "$a" = Yes ] && [ "$b" = "100%" ] || exit 1
    [ "${MODE:-}" = stuck ] || echo 104595423 >"$T/sys/sda1/size"
    [ "${MODE:-}" != moved ] || echo 2048 >"$T/sys/sda1/start" ;;
  *-sm*) echo "BYT;"; echo "/dev/sda:104857600s:scsi:512:4096:${LABEL:-gpt}:Disk:;" ;;
esac'
}
run() { PATH="$tmp/bin:/usr/bin:/bin" bash "$target" "$@" >"$tmp/out" 2>&1; }
count() { grep -c -- "$1" "$tmp/calls" || true; }

setup; run
ok "확인만: 종료 코드" 0 $?
ok "확인만: 변경 명령 없음" 0 "$(count .)"

setup; stub growpart 'echo "growpart $*" >>"$T/calls"; echo 104595423 >"$T/sys/sda1/size"'
run --apply --gpt-backup "$tmp/gpt.bin"
ok "growpart 경로" 0 $?
ok "growpart 경로: parted 로 넓히지 않음" 0 "$(count resizepart)"
ok "growpart 경로: resize2fs" 1 "$(count '^resize2fs /dev/sda1')"
ok "파티션 표 백업 크기" 17408 "$(wc -c <"$tmp/gpt.bin" | tr -d ' ')"

if PATH="/usr/bin:/bin:/usr/sbin:/sbin" command -v growpart >/dev/null; then
  echo "건너뜀: 시스템에 growpart 가 있어 parted 경로 6건을 시험하지 못한다"
else
  setup; run --apply --gpt-backup "$tmp/gpt.bin"
  ok "parted 경로" 0 $?
  ok "parted 경로: GPT 먼저 고침" 1 "$(count '--fix')"
  setup; MODE=stuck run --apply --gpt-backup "$tmp/gpt.bin"
  ok "커지지 않으면 실패" 1 $?
  ok "커지지 않으면 resize2fs 안 함" 0 "$(count '^resize2fs')"
  setup; MODE=moved run --apply --gpt-backup "$tmp/gpt.bin"
  ok "시작이 바뀌면 실패" 1 $?
  ok "시작이 바뀌면 resize2fs 안 함" 0 "$(count '^resize2fs')"
fi

setup; echo 104595423 >"$tmp/sys/sda1/size"; run --apply
ok "이미 찬 파티션" 0 $?
ok "이미 찬 파티션: 표는 안 건드림" 0 "$(count parted)"
ok "이미 찬 파티션: 파일시스템은 맞춤" 1 "$(count '^resize2fs')"
setup; echo 90000000 >"$tmp/sys/sda15/start"; run --apply
ok "뒤에 다른 파티션" 2 $?
setup; FS=xfs run --apply
ok "ext4 아님" 2 $?
setup; LABEL=msdos run --apply
ok "GPT 아님" 2 $?
setup; FAKE_UID=1000 run --apply
ok "root 아님" 2 $?
setup; : >"$tmp/gpt.bin"; run --apply --gpt-backup "$tmp/gpt.bin"
ok "백업 파일 덮어쓰기 거부" 2 $?
setup; run --nope
ok "모르는 인자" 2 $?

printf '통과 %d, 실패 %d\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
