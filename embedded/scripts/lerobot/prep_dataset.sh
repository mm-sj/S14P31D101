#!/usr/bin/env bash
# prep_dataset.sh — 60_make_processed_dataset.py 의 사용자 친화 wrapper.
#
# 사용:
#   ./scripts/lerobot/prep_dataset.sh
#   (interactive: dataset + 모드 선택)
#
# 메뉴 따라 dataset/모드 고르면 자동으로:
#   - src = ssafy-d101/<선택한 dataset>
#   - dst = ssafy-d101/<선택한 dataset><모드 suffix>
#   - 진행 확인 후 ffmpeg 실행
#
# S14P31D101-368 Phase E.

set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

CACHE_DIR="$HOME/.cache/huggingface/lerobot/ssafy-d101"

# === 1) dataset 목록 ===
if [[ ! -d "$CACHE_DIR" ]]; then
    echo "[error] dataset cache 없음: $CACHE_DIR" >&2
    exit 1
fi

echo "=== 사용 가능한 dataset ==="
mapfile -t datasets < <(ls "$CACHE_DIR" 2>/dev/null | grep -vE '\.bak|^eval_' | sort)
if [[ ${#datasets[@]} -eq 0 ]]; then
    echo "[error] dataset 없음."
    exit 1
fi
for i in "${!datasets[@]}"; do
    printf "  %2d) %s\n" "$((i+1))" "${datasets[$i]}"
done

read -rp "Dataset 선택 [1-${#datasets[@]}]: " choice
ds_idx=$((choice - 1))
if [[ "$ds_idx" -lt 0 || "$ds_idx" -ge "${#datasets[@]}" ]]; then
    echo "[error] 잘못된 선택" >&2
    exit 1
fi
SRC_NAME="${datasets[$ds_idx]}"
SRC="ssafy-d101/$SRC_NAME"

# === 2) 모드 선택 ===
echo ""
echo "=== 처리 모드 ==="
echo "  1) roi-center      (매트 중앙 4:3 crop+resize — 현재 학습된 lab1to4_roi 와 동일 방식)"
echo "  2) roi-half-left   (사용자 왼팔 task — 카메라 오른쪽 영역 + 90° CW + letterbox)"
echo "  3) roi-half-right  (사용자 오른팔 task — 카메라 왼쪽 영역 + 90° CCW + letterbox)"
echo "  4) mask            (drawbox 검정 fill — 기존 모드)"
echo "  5) crop            (640×320 crop — 기존 모드)"
echo ""
echo "  ⚠️ 왼팔/오른팔 = 사용자 기준 (카메라 시점과 좌우 반대)"
read -rp "모드 선택 [1-5]: " mode_choice
case "$mode_choice" in
    1) MODE="roi-crop-resize"; SUFFIX="_roi" ;;
    2) MODE="roi-half-left";   SUFFIX="_halfL" ;;
    3) MODE="roi-half-right";  SUFFIX="_halfR" ;;
    4) MODE="mask";            SUFFIX="_masked" ;;
    5) MODE="crop";            SUFFIX="_cropped" ;;
    *) echo "[error] 잘못된 모드" >&2; exit 1 ;;
esac

DST="$SRC$SUFFIX"
DST_DIR="$CACHE_DIR/$(basename "$DST")"

# === 3) 기존 dst 확인 ===
if [[ -d "$DST_DIR" ]]; then
    echo ""
    echo "[warn] 대상 dataset 이 이미 존재: $DST_DIR"
    read -rp "옮길까요? (y) 백업 후 진행 / (n) 취소 / (f) 강제 삭제: " ow_choice
    case "$ow_choice" in
        y|Y)
            BACKUP="$DST_DIR.bak.$(date +%Y%m%d-%H%M%S)"
            mv "$DST_DIR" "$BACKUP"
            echo "[ok] 백업: $BACKUP"
            ;;
        f|F)
            rm -rf "$DST_DIR"
            echo "[ok] 삭제됨"
            ;;
        *)
            echo "취소"
            exit 0
            ;;
    esac
fi

# === 4) 확인 ===
echo ""
echo "=== 실행 계획 ==="
echo "  src    = $SRC"
echo "  dst    = $DST"
echo "  mode   = $MODE"
echo "  codec  = av1_nvenc (default — NVIDIA HW AV1, BtbN ffmpeg 자동 사용)"
echo ""
read -rp "진행할까요? [y/N]: " confirm
if [[ "$confirm" != "y" && "$confirm" != "Y" ]]; then
    echo "취소"
    exit 0
fi

# === 5) 실행 ===
"$ROOT/scripts/lerobot/60_make_processed_dataset.py" \
    --src "$SRC" --dst "$DST" --mode "$MODE"

echo ""
echo "[done] 생성됨: $DST"
echo "       경로: $DST_DIR"
echo ""
echo "다음 단계:"
echo "  - 결과 mp4 확인: ls $DST_DIR/videos/observation.images.front/chunk-000/"
echo "  - hub push: DATASET_REPO_ID=$DST ./scripts/lerobot/27_push_dataset_to_hub.sh"
