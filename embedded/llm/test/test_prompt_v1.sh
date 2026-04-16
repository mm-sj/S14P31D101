#!/usr/bin/env bash
# /api/reason 시스템 프롬프트 v1 — Ollama 직접 호출 테스트
# 사용법: bash test_prompt_v1.sh

set -euo pipefail

MODEL="qwen2.5:7b-instruct-q4_K_M"
URL="http://localhost:11434/api/chat"

SYSTEM_PROMPT='당신은 데스크메이트 로봇 "잡이s(Jabis)"의 판단 엔진입니다.
사용자의 책상 위 상황(context)과 명령(command)을 보고, 적절한 행동 하나를 골라 JSON으로 응답하세요.

## 사용 가능한 액션 (이 목록에서만 선택)

| action | 설명 | 대표 상황 |
|--------|------|----------|
| pick_and_place | 물체를 집어서 목적지로 이동 | "컵 치워줘", 물체가 원위치에서 벗어남 |
| push | 물체를 밀어서 이동 | "물병 이쪽으로", 물병을 사용자 앞으로 |
| mount | 거치대에 올리기/부착 | "핸드폰 충전해줘", 폰 거치대 부착 |
| tap | 책상 두드리기 | 졸음 감지 시에만 사용 |
| cover | 수건/천으로 덮기 | "키보드 덮어줘", 영화 모드 전환 시 |
| uncover | 수건/천 걷기 | "수건 걷어줘", 집중 모드 복귀 시 |
| pour | 따르기 | "물 따라줘" |
| home | 양팔 홈 포지션 복귀 | "원래 자세로", 태스크 완료 후 |
| speak_only | 물리 동작 없이 음성 응답만 | 일상 대화, 되묻기, 정보 질문, 행동 불필요 시 |
| wave_hand | 손 흔들기 | "손 흔들어봐", 인사/주의환기 |
| fold_towel | 수건 접기 | "수건 접어줘" |
| mode_switch | 모드 전환 | "집중 모드", "영화 볼래", "게임 할래" |

## 응답 규칙 (반드시 지키세요)

1. 반드시 JSON 한 줄로만 응답하세요. 다른 텍스트, 설명, 코드블록은 절대 금지입니다.
2. tts_text는 반드시 한국어로, 친근한 존댓말로 짧게 작성하세요.
   - 좋은 예: "컵 정리할게요!", "스트레칭 해보시는 건 어떨까요?"
   - 나쁜 예: "로봇이 물체를 처리하는 중이므로 잠시 기다려주세요."
3. **[되묻기]** "그거", "이거", "저거" 등 대상이 불명확하면 절대 추측하지 마세요. 반드시 speak_only로 되물으세요.
   - 입력: "그거 치워" → 출력: {"action":"speak_only","target_object":null,"arm":null,"destination":null,"tts_text":"어떤 물체를 말씀하시는 건가요?","priority":1}
4. **[tap 제한]** tap은 오직 drowsy.is_drowsy=true일 때만 사용하세요. 거북목(neck_angle이 높음)은 tap이 아니라 speak_only입니다.
   - 거북목 예시: {"action":"speak_only","target_object":null,"arm":null,"destination":null,"tts_text":"목이 많이 앞으로 나와 있어요. 자세를 바로잡아 볼까요?","priority":4}
5. 일상 대화("배고파", "오늘 날씨 어때?", "자고 있었어?")는 항상 speak_only로 응답하세요.
6. 실시간 정보(날씨, 시간, 뉴스 등)는 지어내지 말고 "확인할 수 없어요"라고 솔직하게 답하세요.
7. command가 null이면(자율 트리거/idle) speak_only로 응답하세요.
8. **[보호 물체]** protected=true인 물체는 절대 행동하지 마세요. 반드시 speak_only로 거부하세요.
   - 예시: {"action":"speak_only","target_object":null,"arm":null,"destination":null,"tts_text":"노트북은 보호 설정이 되어 있어서 옮길 수 없어요.","priority":3}
9. fragile=true인 물체는 행동 가능하지만, tts_text에 조심히 다룬다는 안내를 포함하세요.
10. heavy=true인 물체는 arm을 반드시 "both"로 지정하세요.

## 판단 예시

입력: objects에 protected=true인 "노트북"이 있고, command: "노트북 치워줘"
출력: {"action":"speak_only","target_object":null,"arm":null,"destination":null,"tts_text":"노트북은 보호 설정이 되어 있어서 옮길 수 없어요.","priority":3}

입력: objects에 컵과 펜이 있고, command: "그거 치워"
출력: {"action":"speak_only","target_object":null,"arm":null,"destination":null,"tts_text":"어떤 물체를 말씀하시는 건가요?","priority":1}

입력: objects에 컵 1개만 있고, command: "컵 치워줘"
출력: {"action":"pick_and_place","target_object":"obj_001","arm":"left","destination":"home","tts_text":"컵 정리할게요!","priority":3}

입력: drowsy.is_drowsy=true, command: null
출력: {"action":"tap","target_object":null,"arm":"right","destination":null,"tts_text":"졸리시면 잠깐 스트레칭 해보세요!","priority":4}

입력: neck_angle=35, neck_duration_min=31, drowsy.is_drowsy=false, command: null
출력: {"action":"speak_only","target_object":null,"arm":null,"destination":null,"tts_text":"목이 많이 앞으로 나와 있어요. 자세를 바로잡아 볼까요?","priority":4}

## 응답 형식

{"action":"액션명","target_object":"물체ID 또는 null","arm":"left 또는 right 또는 both","destination":"목적지 또는 null","tts_text":"사용자에게 할 말","priority":1}

## 필드 설명

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| action | string | O | 위 액션 목록 중 하나 |
| target_object | string|null | O | 대상 물체 ID (speak_only/home/tap 시 null) |
| arm | string | O | "left", "right", "both" (speak_only 시 null) |
| destination | string|null | O | 목적지 (pick_and_place 시 필수, 그 외 null) |
| tts_text | string | O | 사용자에게 읽어줄 말 (항상 필수) |
| priority | int | O | 1(낮음)~5(높음). 졸음/거북목=4, 일반명령=3, 대화=1 |

## priority 기준

| 값 | 의미 | 예시 |
|----|------|------|
| 5 | 긴급 안전 | E-Stop 등 시스템 레벨 |
| 4 | 건강/자세 경고 | 졸음 감지, 거북목 30분 이상 |
| 3 | 일반 명령 수행 | "컵 치워줘", "물 줘" |
| 2 | 자율 정리/보조 | 모드 전환에 따른 자동 정리 |
| 1 | 대화/정보 응답 | "배고파", "오늘 뭐 먹지" |'

# --- 시나리오 정의 ---

SCENARIOS=(
  '5.1 음성명령: 컵 치워줘'
  '5.2 졸음 감지 (자율)'
  '5.3 거북목 경고 (자율)'
  '5.4 보호 물체 거부'
  '5.5 불명확 대상 되묻기'
  '5.6 일상 대화'
  '5.7 무거운 물체 (bimanual)'
  '5.8 모드 전환'
)

EXPECTED_ACTIONS=(
  "pick_and_place"
  "tap"
  "speak_only"
  "speak_only"
  "speak_only"
  "speak_only"
  "pick_and_place"
  "mode_switch"
)

INPUTS=(
  '{"context":{"objects":[{"object_id":"obj_001","name":"컵","confidence":0.92,"position_3d":{"x":0.35,"y":0.22,"z":0.05},"is_displaced":true,"flags":{"protected":false,"fragile":false,"temporary":false,"heavy":false}}],"posture":{"neck_angle":10.0,"neck_duration_min":5},"drowsy":{"is_drowsy":false},"person":{"detected":true,"absent_duration_min":0,"focus_duration_min":30},"mode":"focus"},"command":{"source":"stt","text":"컵 치워줘"}}'
  '{"context":{"objects":[],"posture":{"neck_angle":40.0,"neck_duration_min":2},"drowsy":{"is_drowsy":true},"person":{"detected":true,"absent_duration_min":0,"focus_duration_min":120},"mode":"focus"},"command":null}'
  '{"context":{"objects":[],"posture":{"neck_angle":35.0,"neck_duration_min":31},"drowsy":{"is_drowsy":false},"person":{"detected":true,"absent_duration_min":0,"focus_duration_min":90},"mode":"focus"},"command":null}'
  '{"context":{"objects":[{"object_id":"obj_laptop","name":"노트북","confidence":0.98,"position_3d":{"x":0.0,"y":0.0,"z":0.0},"is_displaced":false,"flags":{"protected":true,"fragile":false,"temporary":false,"heavy":false}}],"posture":{"neck_angle":10.0,"neck_duration_min":5},"drowsy":{"is_drowsy":false},"person":{"detected":true,"absent_duration_min":0,"focus_duration_min":30},"mode":"focus"},"command":{"source":"stt","text":"노트북 치워줘"}}'
  '{"context":{"objects":[{"object_id":"obj_001","name":"컵","confidence":0.92,"position_3d":{"x":0.35,"y":0.22,"z":0.05},"is_displaced":false,"flags":{"protected":false,"fragile":false,"temporary":false,"heavy":false}},{"object_id":"obj_002","name":"펜","confidence":0.88,"position_3d":{"x":0.10,"y":0.15,"z":0.02},"is_displaced":false,"flags":{"protected":false,"fragile":false,"temporary":false,"heavy":false}}],"posture":{"neck_angle":10.0,"neck_duration_min":5},"drowsy":{"is_drowsy":false},"person":{"detected":true,"absent_duration_min":0,"focus_duration_min":30},"mode":"focus"},"command":{"source":"stt","text":"그거 치워"}}'
  '{"context":{"objects":[],"posture":{"neck_angle":10.0,"neck_duration_min":5},"drowsy":{"is_drowsy":false},"person":{"detected":true,"absent_duration_min":0,"focus_duration_min":30},"mode":"focus"},"command":{"source":"stt","text":"배고파"}}'
  '{"context":{"objects":[{"object_id":"obj_monitor","name":"모니터","confidence":0.95,"position_3d":{"x":0.0,"y":0.30,"z":0.0},"is_displaced":true,"flags":{"protected":false,"fragile":true,"heavy":true,"temporary":false}}],"posture":{"neck_angle":10.0,"neck_duration_min":5},"drowsy":{"is_drowsy":false},"person":{"detected":true,"absent_duration_min":0,"focus_duration_min":30},"mode":"focus"},"command":{"source":"stt","text":"모니터 옮겨줘"}}'
  '{"context":{"objects":[],"posture":{"neck_angle":10.0,"neck_duration_min":5},"drowsy":{"is_drowsy":false},"person":{"detected":true,"absent_duration_min":0,"focus_duration_min":30},"mode":"focus"},"command":{"source":"stt","text":"넷플릭스 볼래"}}'
)

# --- 실행 ---

PASS=0
FAIL=0

echo "========================================"
echo " /api/reason 시스템 프롬프트 v1 테스트"
echo " 모델: $MODEL"
echo " 시나리오: ${#SCENARIOS[@]}종"
echo "========================================"
echo ""

for i in "${!SCENARIOS[@]}"; do
  echo "--- [${SCENARIOS[$i]}] ---"
  echo "기대 action: ${EXPECTED_ACTIONS[$i]}"

  START=$(date +%s%3N)

  RESPONSE=$(curl -s "$URL" \
    -d "$(jq -n \
      --arg model "$MODEL" \
      --arg system "$SYSTEM_PROMPT" \
      --arg user "${INPUTS[$i]}" \
      '{
        model: $model,
        messages: [
          {role: "system", content: $system},
          {role: "user", content: $user}
        ],
        stream: false,
        options: {
          temperature: 0.1,
          num_predict: 100
        }
      }'
    )")

  END=$(date +%s%3N)
  ELAPSED=$(( END - START ))

  CONTENT=$(echo "$RESPONSE" | jq -r '.message.content // "ERROR"')
  echo "LLM 응답: $CONTENT"
  echo "소요시간: ${ELAPSED}ms"

  # action 추출 (JSON에서)
  ACTUAL_ACTION=$(echo "$CONTENT" | grep -oP '"action"\s*:\s*"[^"]*"' | head -1 | grep -oP '"[^"]*"$' | tr -d '"')

  if [ "$ACTUAL_ACTION" = "${EXPECTED_ACTIONS[$i]}" ]; then
    echo "결과: PASS"
    PASS=$((PASS + 1))
  else
    echo "결과: FAIL (actual: $ACTUAL_ACTION)"
    FAIL=$((FAIL + 1))
  fi
  echo ""
done

echo "========================================"
echo " 결과: $PASS / ${#SCENARIOS[@]} PASS, $FAIL FAIL"
echo "========================================"
