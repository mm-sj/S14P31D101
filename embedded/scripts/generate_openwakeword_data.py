"""openwakeword 학습용 데이터 생성.

목적:
- Positive: "자비스" 다양한 발음/문맥 합성 (3 voices × prosody × phrases)
- Negative: 자비스가 아닌 한국어 발화 (특히 "자"로 시작하는 단어 강조)

출력:
  dataset/
    positive/   # 자비스 WAV
    negative/   # 비자비스 WAV

각 WAV: 16kHz mono s16 PCM

사용:
  uv run python generate_data.py
"""

import asyncio
import subprocess
import sys
from pathlib import Path

import edge_tts
from tqdm.asyncio import tqdm as atqdm

OUT_DIR = Path("dataset")
POS_DIR = OUT_DIR / "positive"
NEG_DIR = OUT_DIR / "negative"
POS_DIR.mkdir(parents=True, exist_ok=True)
NEG_DIR.mkdir(parents=True, exist_ok=True)

# 한국어 보이스 3종 (외래어 인식에 강한 HyunsuMultilingual 포함)
VOICES = [
    "ko-KR-HyunsuMultilingualNeural",
    "ko-KR-SunHiNeural",
    "ko-KR-InJoonNeural",
]

# 발음 변형 (rate × pitch)
PROSODY = [
    {"rate": "+0%", "pitch": "+0Hz"},
    {"rate": "-15%", "pitch": "+0Hz"},
    {"rate": "+15%", "pitch": "+0Hz"},
    {"rate": "+0%", "pitch": "-20Hz"},
    {"rate": "+0%", "pitch": "+20Hz"},
    {"rate": "-10%", "pitch": "+15Hz"},
    {"rate": "+10%", "pitch": "-15Hz"},
]

# Positive: "자비스" 포함 다양한 문맥
POSITIVE_PHRASES = [
    "자비스",
    "자비스야",
    "자비스.",
    "자비스!",
    "자비스, 도와줘",
    "자비스야 일어나",
    "자비스 거기 있어?",
    "야 자비스",
    "어 자비스",
    "자비스 시작해",
    "자비스 들려?",
    "자비스 해줘",
    "자비스 불러봐",
    "자비스, 반가워",
    "자비스, 잠깐만",
]

# Negative: 자비스가 아닌 한국어 발화
# 특히 "자"로 시작하는 단어 → false positive 방지
NEGATIVE_PHRASES = [
    # "자" 시작 단어 (중요)
    "자기야",
    "자전거",
    "자동차",
    "자고 있어",
    "자연스럽다",
    "자세히 봐",
    "자료를 찾아봐",
    "자유로워",
    "자본주의",
    "자장면",
    "자격증",
    "자식이",
    "자막을 켜줘",
    "자주 가는",
    "자갈",
    "자판기",
    "자원봉사",
    "자영업",
    "자판 치기",
    "자갈치",
    "자 다 같이 가자",
    "자 이제 시작",
    "자 누가 먼저",
    # 비슷한 음절 조합
    "재미있다",
    "재수가 없다",
    "재료가 부족해",
    "저기 봐봐",
    "저 사람",
    "제비가 왔다",
    "지비스",
    "마비스",
    "가비스",
    "카비스",
    # 일반 대화
    "안녕하세요",
    "오늘 날씨가 좋네요",
    "커피 한잔 하실래요",
    "점심 먹으러 가자",
    "밥 먹었어요",
    "잘 지냈어",
    "어디 가세요",
    "몇 시예요",
    "고마워요",
    "괜찮아요",
    "미안합니다",
    "화장실 어디예요",
    "이거 얼마예요",
    # 로봇 명령어 (유사 맥락)
    "불 켜줘",
    "음악 틀어줘",
    "날씨 알려줘",
    "타이머 5분",
    "알람 맞춰",
    "전화 걸어줘",
    "메시지 보내줘",
    "일정 확인해줘",
    "날 깨워줘",
    "스피커 볼륨 올려",
]


async def synth(text: str, voice: str, rate: str, pitch: str, out_mp3: Path) -> None:
    com = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
    await com.save(str(out_mp3))


def mp3_to_wav(mp3: Path, wav: Path) -> None:
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(mp3),
            "-ar", "16000", "-ac", "1", "-sample_fmt", "s16",
            str(wav),
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def sanitize(s: str, maxlen: int = 40) -> str:
    """파일명으로 쓸 수 있게 변환."""
    out = "".join(c if c.isalnum() or c in "._-" else "_" for c in s)
    return out[:maxlen]


async def generate_set(phrases: list[str], out_dir: Path, prefix: str,
                        prosody: list[dict], voices: list[str]) -> int:
    """phrases × voices × prosody 조합으로 WAV 생성. 완료 개수 반환."""
    tasks = []
    tasks_info = []
    for idx_p, phrase in enumerate(phrases):
        for idx_v, voice in enumerate(voices):
            for idx_r, p in enumerate(prosody):
                stem = f"{prefix}_{idx_p:03d}_{idx_v}_{idx_r}_{sanitize(phrase)}"
                mp3 = out_dir / f"{stem}.mp3"
                tasks.append(synth(phrase, voice, p["rate"], p["pitch"], mp3))
                tasks_info.append((mp3, stem))

    print(f"  {len(tasks)}개 합성 중...")
    batch_size = 20
    for i in range(0, len(tasks), batch_size):
        await asyncio.gather(*tasks[i:i + batch_size])
        print(f"    합성 진행: {min(i + batch_size, len(tasks))}/{len(tasks)}")

    print(f"  WAV 변환 중...")
    count = 0
    for mp3, stem in tasks_info:
        wav = out_dir / f"{stem}.wav"
        try:
            mp3_to_wav(mp3, wav)
            mp3.unlink()  # MP3 삭제 (WAV만 보존)
            count += 1
        except Exception as e:
            print(f"    변환 실패: {stem}: {e}")
    return count


async def main() -> None:
    print("=" * 60)
    print("openwakeword 학습 데이터 생성")
    print("=" * 60)

    print(f"\n[Positive] '자비스' 포함 문구")
    print(f"  phrases: {len(POSITIVE_PHRASES)}, voices: {len(VOICES)}, prosody: {len(PROSODY)}")
    print(f"  예상 생성: {len(POSITIVE_PHRASES) * len(VOICES) * len(PROSODY)}개")
    pos_count = await generate_set(POSITIVE_PHRASES, POS_DIR, "pos", PROSODY, VOICES)
    print(f"  완료: {pos_count}개 → {POS_DIR}")

    print(f"\n[Negative] 비자비스 문구")
    # negative는 prosody 줄여서 수 조절 (이미 phrases 수 많음)
    neg_prosody = PROSODY[:3]  # 3개만 사용
    print(f"  phrases: {len(NEGATIVE_PHRASES)}, voices: {len(VOICES)}, prosody: {len(neg_prosody)}")
    print(f"  예상 생성: {len(NEGATIVE_PHRASES) * len(VOICES) * len(neg_prosody)}개")
    neg_count = await generate_set(NEGATIVE_PHRASES, NEG_DIR, "neg", neg_prosody, VOICES)
    print(f"  완료: {neg_count}개 → {NEG_DIR}")

    print("\n" + "=" * 60)
    print(f"총 완료: positive {pos_count}개 + negative {neg_count}개")
    print(f"출력 디렉토리: {OUT_DIR.absolute()}")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
