#!/usr/bin/env bash
# 클라우드에서 디스크를 늘린 뒤, 재부팅 없이 파티션과 ext4 파일시스템을 끝까지 넓힌다. VM 안에서 실행한다.
#
# 사용: sudo bash grow-root-disk.sh [--apply] [--mount /] [--gpt-backup FILE]
#   --apply 가 없으면 상태와 계획만 보여 주고 아무것도 바꾸지 않는다.
# 전제: GPT, 512바이트 논리 섹터, ext4, 넓힐 파티션이 디스크의 마지막 파티션.
# growpart 가 있으면 쓰고, 없으면 parted 로 한다(새 패키지를 설치하지 않는다).
# 지원 OS: Linux. 다른 OS에서는 디스크 도구를 부르기 전에 멈춘다.
# 종료 코드: 0 완료 또는 할 일 없음, 1 실행 실패, 2 사용법·사전 조건 오류, 3 비지원 OS
#
# 테스트용 환경변수: GROW_SYS(기본 /sys/class/block), GROW_DEV(기본 /dev)
set -euo pipefail
export PATH="$PATH:/usr/sbin:/sbin"

SYS="${GROW_SYS:-/sys/class/block}"
DEV="${GROW_DEV:-/dev}"
MOUNT=/
APPLY=0
BACKUP=""

stop() { printf '중단: %s\n' "$2" >&2; exit "$1"; }

while [ $# -gt 0 ]; do
  case "$1" in
    --apply) APPLY=1; shift ;;
    --mount) [ $# -ge 2 ] || stop 2 "--mount 값이 없다"; MOUNT="$2"; shift 2 ;;
    --gpt-backup) [ $# -ge 2 ] || stop 2 "--gpt-backup 값이 없다"; BACKUP="$2"; shift 2 ;;
    *) stop 2 "모르는 인자: $1" ;;
  esac
done

command -v uname >/dev/null || stop 2 "uname 이 없다"
os="$(uname -s)"
[ "$os" = Linux ] || stop 3 "지원하지 않는 OS다: $os. 지원 OS: Linux(ext4 루트 디스크). 디스크를 늘린 Linux VM 안에서 다시 실행한다"

for c in findmnt lsblk parted resize2fs dd; do
  command -v "$c" >/dev/null || stop 2 "$c 가 없다"
done

src="$(findmnt -no SOURCE "$MOUNT")" || stop 2 "마운트를 찾지 못했다: $MOUNT"
fstype="$(findmnt -no FSTYPE "$MOUNT")"
[ "$fstype" = ext4 ] || stop 2 "ext4 만 지원한다(지금 $fstype)"
part="${src##*/}"
[ -f "$SYS/$part/partition" ] || stop 2 "파티션이 아니다: $src (LVM 등은 지원하지 않는다)"
num="$(cat "$SYS/$part/partition")"
disk="$(lsblk -nro PKNAME "$src" | head -n 1)"
[ -n "$disk" ] && [ -f "$SYS/$disk/size" ] || stop 2 "상위 디스크를 찾지 못했다: $src"
[ "$(cat "$SYS/$disk/queue/logical_block_size")" = 512 ] || stop 2 "512바이트 섹터만 지원한다"

start="$(cat "$SYS/$part/start")"
size="$(cat "$SYS/$part/size")"
total="$(cat "$SYS/$disk/size")"
while read -r name type; do
  [ "$type" = part ] || continue
  [ "$(cat "$SYS/$name/start")" -le "$start" ] || stop 2 "$part 뒤에 다른 파티션($name)이 있다"
done < <(lsblk -nro NAME,TYPE "$DEV/$disk")

free=$((total - start - size))
printf '디스크 %s: %s 섹터 / 파티션 %s: 시작 %s, 크기 %s / 뒤쪽 여유 %s MiB\n' \
  "$disk" "$total" "$part" "$start" "$size" "$((free / 2048))"
grow=0
[ "$free" -gt 4096 ] && grow=1
if [ "$APPLY" = 0 ]; then
  if [ "$grow" = 1 ]; then
    echo "계획: 파티션 표 백업 → 파티션 $num 확장 → resize2fs. 실행하려면 --apply"
  else
    echo "파티션은 이미 디스크 끝까지 차 있다"
  fi
  exit 0
fi

[ "$(id -u)" = 0 ] || stop 2 "root 로 실행한다"
if [ "$grow" = 1 ]; then
  table="$(parted -sm "$DEV/$disk" unit s print 2>/dev/null </dev/null || true)"
  grep -q ':gpt:' <<<"$table" || stop 2 "GPT 파티션 표가 아니다"

  BACKUP="${BACKUP:-/var/tmp/gpt-$disk-$(date +%Y%m%dT%H%M%S).bin}"
  [ ! -e "$BACKUP" ] || stop 2 "이미 있는 백업 파일: $BACKUP"
  dd if="$DEV/$disk" of="$BACKUP" bs=512 count=34 status=none
  [ "$(dd if="$BACKUP" bs=1 skip=512 count=8 status=none)" = "EFI PART" ] || stop 1 "파티션 표 백업이 올바르지 않다"
  echo "파티션 표 백업: $BACKUP (VM 밖에도 복사해 둔다)"

  if command -v growpart >/dev/null; then
    growpart "$DEV/$disk" "$num" || stop 1 "growpart 실패"
  else
    # 디스크가 커지면 GPT 백업 헤더가 끝에 있지 않다. 먼저 고친다.
    parted --script --fix "$DEV/$disk" print >/dev/null </dev/null || stop 1 "GPT 를 고치지 못했다"
    # 사용 중인 파티션은 확인을 묻는다. 확인(Yes)과 끝 위치(100%)를 차례로 넣는다.
    printf 'Yes\n100%%\n' | parted ---pretend-input-tty "$DEV/$disk" resizepart "$num" >/dev/null ||
      stop 1 "parted 실패"
  fi

  new_size="$size"
  for _ in 1 2 3 4 5; do
    new_size="$(cat "$SYS/$part/size")"
    [ "$new_size" -gt "$size" ] && break
    sleep 1
  done
  [ "$(cat "$SYS/$part/start")" = "$start" ] || stop 1 "파티션 시작 위치가 바뀌었다. 파일시스템은 건드리지 않았다"
  [ "$new_size" -gt "$size" ] || stop 1 "파티션이 커지지 않았다. 파일시스템은 건드리지 않았다"
  echo "파티션 크기: $size → $new_size 섹터"
fi

resize2fs "$src" || stop 1 "resize2fs 실패"
df -h "$MOUNT"
