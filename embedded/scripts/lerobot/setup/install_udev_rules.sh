#!/usr/bin/env bash
#
# /etc/udev/rules.d/99-so101.rules 를 레포의 setup/99-so101.rules 로 동기화합니다.
# 팀 공용 4개 보드(시리얼 고정)이므로 한 번 설치하면 끝나고, 이후엔 cmp 로
# 변경 여부만 확인합니다. 차이가 없으면 sudo 도 호출하지 않습니다.
#
# Usage:
#   ./install_udev_rules.sh           # 필요할 때만 sudo 호출
#   ./install_udev_rules.sh --force   # 무조건 다시 설치
#   ./install_udev_rules.sh --check   # 설치 상태만 보고 0/1 반환 (CI/00 훅 용)

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SOURCE_RULES="$SCRIPT_DIR/99-so101.rules"
TARGET_RULES="/etc/udev/rules.d/99-so101.rules"

EXPECTED_SYMLINKS=(
  /dev/so101_leader_left
  /dev/so101_leader_right
  /dev/so101_left
  /dev/so101_right
)

MODE_INSTALL="install"
MODE_CHECK="check"
mode="$MODE_INSTALL"
force=false

for arg in "$@"; do
  case "$arg" in
    --force) force=true ;;
    --check) mode="$MODE_CHECK" ;;
    -h|--help)
      sed -n '2,12p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *)
      echo "[install_udev_rules] 알 수 없는 인자: $arg" >&2
      exit 2
      ;;
  esac
done

if [[ ! -f "$SOURCE_RULES" ]]; then
  echo "[install_udev_rules] FAIL: 레포 룰 파일이 없습니다: $SOURCE_RULES" >&2
  exit 1
fi

symlinks_ok() {
  local link
  for link in "${EXPECTED_SYMLINKS[@]}"; do
    [[ -e "$link" ]] || return 1
  done
  return 0
}

symlink_count() {
  local link count=0
  for link in "${EXPECTED_SYMLINKS[@]}"; do
    [[ -e "$link" ]] && count=$((count + 1))
  done
  printf '%s' "$count"
}

rules_match() {
  [[ -f "$TARGET_RULES" ]] && cmp -s "$SOURCE_RULES" "$TARGET_RULES"
}

print_state() {
  echo "[install_udev_rules] 룰 파일: $TARGET_RULES"
  if [[ ! -f "$TARGET_RULES" ]]; then
    echo "  - 상태: 미설치"
  elif rules_match; then
    echo "  - 상태: 최신 (레포와 동일)"
  else
    echo "  - 상태: 오래됨 또는 수동 수정됨 (레포와 다름)"
  fi
  echo "[install_udev_rules] 심링크:"
  local link
  for link in "${EXPECTED_SYMLINKS[@]}"; do
    if [[ -e "$link" ]]; then
      echo "  - OK   $link -> $(readlink -f "$link")"
    else
      echo "  - MISS $link"
    fi
  done
}

if [[ "$mode" == "$MODE_CHECK" ]]; then
  if rules_match; then
    exit 0
  fi
  print_state
  exit 1
fi

if ! $force && rules_match; then
  if symlinks_ok; then
    echo "[install_udev_rules] 이미 최신입니다. 스킵."
  else
    echo "[install_udev_rules] 룰 파일은 이미 최신입니다. 재설치는 스킵합니다."
    echo "[install_udev_rules] 현재 연결된 안정 심링크: $(symlink_count)/${#EXPECTED_SYMLINKS[@]}"
    echo "  - 일부 보드가 아직 연결되지 않았을 수 있습니다."
  fi
  exit 0
fi

print_state
echo
echo "[install_udev_rules] sudo 권한으로 설치를 시작합니다."
echo "  cp  $SOURCE_RULES -> $TARGET_RULES"

if ! sudo install -m 644 -o root -g root "$SOURCE_RULES" "$TARGET_RULES"; then
  echo "[install_udev_rules] FAIL: 룰 파일 설치 실패" >&2
  exit 1
fi

if ! sudo udevadm control --reload-rules; then
  echo "[install_udev_rules] FAIL: udevadm reload-rules 실패" >&2
  exit 1
fi

if ! sudo udevadm trigger --subsystem-match=tty; then
  echo "[install_udev_rules] WARN: udevadm trigger 실패 — 보드 재인식이 안 될 수 있습니다." >&2
fi

# udev 가 심링크 생성을 끝낼 시간을 잠깐 줍니다.
sleep 1

echo
echo "[install_udev_rules] 설치 후 상태:"
print_state

if rules_match; then
  echo
  if symlinks_ok; then
    echo "[install_udev_rules] OK: 룰 설치 완료, 4개 심링크 모두 활성화되었습니다."
  else
    echo "[install_udev_rules] OK: 룰 설치 완료."
    echo "  - 현재 연결된 안정 심링크: $(symlink_count)/${#EXPECTED_SYMLINKS[@]}"
    echo "  - 일부 보드가 안 꽂혀 있으면 심링크가 안 보이는 것이 정상입니다."
  fi
  exit 0
fi

echo
echo "[install_udev_rules] FAIL: 룰 파일 설치 후에도 대상 파일이 레포와 일치하지 않습니다." >&2
exit 1
