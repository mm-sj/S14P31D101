"""S14P31D101-326 — edge_quiet 환각 차단 sweep 측정.

Phase 2A (본 PR): 측정 인프라 + baseline + spot-check 1건.
Phase 2B (후속): --sweep 으로 전체 trial 일괄 (본 단계 비활성).

운영 일치 모델: faster-whisper small / cpu / int8 / beam=1 / vad_filter=True.
환각 판정: embedded.llm.reason.HALLUCINATION_PATTERNS (정확 일치 매칭, 319 재사용).

Usage:
    cd /home/gunho/S14P31D101
    embedded/.venv/bin/python tasks/stt_s1_edge_quiet_sweep.py --baseline --out /tmp/baseline_326.json
    embedded/.venv/bin/python tasks/stt_s1_edge_quiet_sweep.py --trial "threshold=0.7,min_speech=250,pad=200" --out /tmp/spot_326.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Optional

import numpy as np
import soundfile as sf

REPO_ROOT = Path(__file__).resolve().parent.parent
EMBEDDED_DIR = REPO_ROOT / "embedded"
sys.path.insert(0, str(EMBEDDED_DIR))

from faster_whisper import WhisperModel  # noqa: E402

try:
    from llm.reason import HALLUCINATION_PATTERNS  # noqa: E402
    PATTERNS_SOURCE = "import:embedded.llm.reason"
except Exception as e:
    HALLUCINATION_PATTERNS = frozenset({
        "고맙습니다",
        "수고하셨습니다",
        "고 수고하셨습니다",
        "감사합니다",
        "수건 폰 책",
        "자비스",
    })
    PATTERNS_SOURCE = f"hardcoded(import_fail:{type(e).__name__})"

REC_DIR = REPO_ROOT / "tasks" / "stt_s1_recordings"
RECORDINGS_JSON = REC_DIR / "recordings.json"
SWEEP_DIR = Path("/tmp/stt_s1_sweep")
SR = 16000


def normalize_text(text: str) -> str:
    text = text.strip()
    text = re.sub(r"[\.\,\!\?\。\、\，\．\!\?\…\"\'\(\)\[\]]+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def is_hallucinated(text: str, expected: str) -> bool:
    text_n = normalize_text(text)
    expected_n = normalize_text(expected)
    if text_n == "" or text_n == expected_n:
        return False
    if any(p in text_n for p in HALLUCINATION_PATTERNS):
        return True
    return text_n != expected_n


def load_expected_map() -> dict[str, str]:
    meta = json.loads(RECORDINGS_JSON.read_text(encoding="utf-8"))
    return {item["filename"]: item["transcript"] for item in meta["items"]}


def db_to_gain(db: float) -> float:
    return 10 ** (db / 20.0)


def make_synth_dataset(expected_map: dict[str, str]) -> list[dict]:
    SWEEP_DIR.mkdir(parents=True, exist_ok=True)
    samples: list[dict] = []

    plan = [
        ("01_short_cup.wav", [-20, -25, -30]),
        ("06_long_trash.wav", [-20, -25, -30]),
        ("11_edge_quiet.wav", [0]),
    ]

    for src_filename, db_drops in plan:
        src_path = REC_DIR / src_filename
        if not src_path.exists():
            sys.exit(f"[error] 원본 wav 누락: {src_path}")
        audio, sr = sf.read(str(src_path))
        if sr != SR:
            sys.exit(f"[error] {src_filename} sr={sr} (16000 필수)")
        if audio.ndim > 1:
            audio = audio[:, 0]
        audio = audio.astype(np.float32, copy=False)

        expected = expected_map.get(src_filename)
        if expected is None:
            sys.exit(f"[error] {src_filename} 정답 텍스트 누락 (recordings.json)")

        for db in db_drops:
            if db == 0:
                samples.append({
                    "path": str(src_path),
                    "expected": expected,
                    "source": src_filename,
                    "db_drop": 0,
                })
                continue

            gain = db_to_gain(db)
            stem = Path(src_filename).stem
            out_path = SWEEP_DIR / f"{stem}_atten{abs(db)}.wav"
            if not out_path.exists():
                attenuated = (audio * gain).astype(np.float32, copy=False)
                sf.write(str(out_path), attenuated, SR, subtype="PCM_16")
            samples.append({
                "path": str(out_path),
                "expected": expected,
                "source": src_filename,
                "db_drop": db,
            })

    return samples


def parse_trial(trial_str: Optional[str]) -> Optional[dict]:
    if not trial_str:
        return None
    out: dict = {}
    for kv in trial_str.split(","):
        kv = kv.strip()
        if not kv:
            continue
        k, _, v = kv.partition("=")
        k = k.strip()
        v = v.strip()
        if k == "threshold":
            out["threshold"] = float(v)
        elif k == "min_speech":
            out["min_speech_duration_ms"] = int(v)
        elif k == "pad":
            out["speech_pad_ms"] = int(v)
        elif k == "min_silence":
            out["min_silence_duration_ms"] = int(v)
        else:
            sys.exit(f"[error] 알 수 없는 trial 키: {k!r}")
    return out


def run_measurement(model: WhisperModel, samples: list[dict],
                    vad_params: Optional[dict]) -> list[dict]:
    out: list[dict] = []
    for s in samples:
        audio, sr = sf.read(s["path"])
        if audio.ndim > 1:
            audio = audio[:, 0]
        audio = audio.astype(np.float32, copy=False)

        kwargs = dict(language="ko", beam_size=1, vad_filter=True)
        if vad_params is not None:
            kwargs["vad_parameters"] = vad_params
        try:
            segments, _info = model.transcribe(audio, **kwargs)
            text = " ".join(seg.text.strip() for seg in segments).strip()
        except Exception as e:
            text = f"[ERROR:{type(e).__name__}:{e}]"

        hall = is_hallucinated(text, s["expected"])
        out.append({**s, "output": text, "hallucinated": hall})
    return out


def summarize(enriched: list[dict]) -> dict:
    n = len(enriched)
    n_hall = sum(1 for s in enriched if s["hallucinated"])
    n_correct = sum(
        1 for s in enriched
        if normalize_text(s["output"]) == normalize_text(s["expected"])
    )
    return {
        "n_samples": n,
        "n_hallucinated": n_hall,
        "n_correct": n_correct,
        "hallucination_rate_pct": (n_hall / n * 100.0) if n else 0.0,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", action="store_true",
                    help="vad_parameters=None (faster-whisper VadOptions default)")
    ap.add_argument("--trial", type=str, default=None,
                    help='예: "threshold=0.7,min_speech=250,pad=200"')
    ap.add_argument("--sweep", action="store_true",
                    help="Phase 2B 전체 sweep (본 PR 비활성)")
    ap.add_argument("--out", type=str, default="results.json")
    args = ap.parse_args()

    if args.sweep:
        sys.exit("[error] --sweep 은 Phase 2B 작업. 본 PR 에서는 --baseline 또는 --trial 사용.")
    if not args.baseline and not args.trial:
        sys.exit("[error] --baseline 또는 --trial 중 하나 지정 필요.")
    if args.baseline and args.trial:
        sys.exit("[error] --baseline 과 --trial 동시 지정 불가.")

    expected_map = load_expected_map()
    samples = make_synth_dataset(expected_map)
    print(f"[info] dataset {len(samples)}건, PATTERNS source={PATTERNS_SOURCE}")

    print("[info] WhisperModel 로딩 (small / cpu / int8)...")
    model = WhisperModel("small", device="cpu", compute_type="int8")

    vad_params = parse_trial(args.trial) if args.trial else None
    config = {
        "model": "small/cpu/int8/beam=1/vad_filter=True",
        "vad_parameters": vad_params,
        "patterns_source": PATTERNS_SOURCE,
    }
    print(f"[info] config={config}")

    enriched = run_measurement(model, samples, vad_params)
    summary = summarize(enriched)
    print(
        f"[result] 환각률 {summary['hallucination_rate_pct']:.1f}% "
        f"({summary['n_hallucinated']}/{summary['n_samples']}), "
        f"정답일치 {summary['n_correct']}/{summary['n_samples']}"
    )

    payload = {
        "config": config,
        "summary": summary,
        "samples": enriched,
    }
    Path(args.out).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"[info] 결과 저장: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
