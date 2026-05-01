"""[S14P31D101-301] dry-run 전 환경 사전 점검.

실행: .venv/bin/python -m benchmarks.preflight  (embedded/ 에서)

체크 항목:
    1. 입력 디바이스 (sounddevice.query_devices)
    2. Ollama 가동 (GET 127.0.0.1:11434/api/tags)
    3. qwen2.5:7b 모델 존재 (위 응답에서 파싱)
    4. 메모리 여유 (/proc/meminfo MemAvailable)
    5. GUI(gdm3) + 큰 RSS 프로세스 — Jetson 8GB 통합 메모리에서 STT+LLM 동시 OOM 방지
    6. tegrastats GR3D 점검 명령 안내(실행은 안 함)

기존 의존성만 사용(sounddevice, httpx). 실패해도 종료 코드만 다르고 콘솔에 실행 가능 명령을 알려준다.
"""
from __future__ import annotations

import os
import subprocess
import sys
from typing import Any

import httpx
import sounddevice as sd

from llm.reason import DEFAULT_MODEL

# Jetson 8GB 통합 메모리에서 STT(small int8 ~500MB) + LLM(qwen2.5-7b q4 ~3.5GB) 동시 적재
# 권장 사용 가능 메모리. 22:19 dry-run에서 available 3.3 GiB로 OOM 발생 → 6GB 이상 권장.
MIN_AVAIL_MB_RECOMMENDED = 6000

OLLAMA_URL = "http://127.0.0.1:11434"
# DEFAULT_MODEL 의 family 매칭 (S14P31D101-306: LLM_MODEL 환경변수 동조)
_LLM_MODEL = os.getenv("LLM_MODEL", "qwen3:1.7b-q4_K_M")
MODEL_NAME_PREFIX = _LLM_MODEL.split(":")[0] + ":" + _LLM_MODEL.split(":")[1].split("-")[0]

USE_COLOR = sys.stdout.isatty()
G = "\033[32m" if USE_COLOR else ""
R = "\033[31m" if USE_COLOR else ""
Y = "\033[33m" if USE_COLOR else ""
B = "\033[34m" if USE_COLOR else ""
RST = "\033[0m" if USE_COLOR else ""


def ok(label: str, detail: str = "") -> None:
    print(f"  {G}[OK]{RST}   {label}" + (f" — {detail}" if detail else ""))


def fail(label: str, detail: str = "", howto: str = "") -> None:
    print(f"  {R}[FAIL]{RST} {label}" + (f" — {detail}" if detail else ""))
    if howto:
        print(f"         {Y}→ {howto}{RST}")


def warn(label: str, detail: str = "") -> None:
    print(f"  {Y}[WARN]{RST} {label}" + (f" — {detail}" if detail else ""))


def info(label: str, detail: str = "") -> None:
    print(f"  {B}[..]{RST}   {label}" + (f" — {detail}" if detail else ""))


# ─────────────────────────────── 체크 함수 ───────────────────────────────


def check_devices() -> bool:
    print(f"\n{B}[1/6] 입력 디바이스{RST}")
    try:
        devices = sd.query_devices()
    except Exception as e:
        fail("sounddevice 조회 실패", repr(e), "USB 마이크 연결 확인 후 재시도")
        return False

    default_in = sd.default.device[0] if isinstance(sd.default.device, (list, tuple)) else None
    inputs = [(i, d) for i, d in enumerate(devices) if d["max_input_channels"] > 0]

    if not inputs:
        fail("입력 디바이스 없음", howto="USB 마이크 연결 후 재실행")
        return False

    for i, d in inputs:
        mark = " *" if i == default_in else "  "
        print(f"     {mark}[{i}] {d['name']} (in={d['max_input_channels']}ch, sr={int(d['default_samplerate'])})")
    print(f"     {Y}* = 기본 입력. 다른 인덱스 쓰려면 --device <N>{RST}")
    ok(f"{len(inputs)}개 입력 디바이스 검출")
    return True


def check_ollama() -> tuple[bool, list[dict[str, Any]]]:
    print(f"\n{B}[2/6] Ollama 가동{RST}")
    try:
        with httpx.Client(timeout=3.0) as client:
            resp = client.get(f"{OLLAMA_URL}/api/tags")
            resp.raise_for_status()
            data = resp.json()
    except httpx.ConnectError:
        fail("Ollama 응답 없음", f"{OLLAMA_URL} 연결 실패",
             "sudo systemctl status ollama (가동 중인지 확인)")
        return False, []
    except Exception as e:
        fail("Ollama 응답 이상", repr(e))
        return False, []

    models = data.get("models", [])
    ok(f"Ollama 응답 OK ({len(models)}개 모델 등록)")
    return True, models


def check_model(models: list[dict[str, Any]]) -> bool:
    print(f"\n{B}[3/6] {DEFAULT_MODEL} 모델 존재{RST}")
    if not models:
        fail("모델 목록 비어 있음", howto=f"ollama pull {DEFAULT_MODEL}")
        return False

    names = [m.get("name", "") for m in models]
    exact = [n for n in names if n == DEFAULT_MODEL]
    family = [n for n in names if n.startswith(MODEL_NAME_PREFIX)]

    if exact:
        ok(f"정확 매칭: {exact[0]}")
        return True
    if family:
        warn(f"family 매칭(권장 모델 다름): {', '.join(family)}",
             f"운영 기본은 {DEFAULT_MODEL}")
        # family라도 측정은 가능. False는 아님.
        return True

    fail(f"{DEFAULT_MODEL} 없음", f"등록된 모델: {', '.join(names) or '없음'}",
         f"ollama pull {DEFAULT_MODEL}")
    return False


def check_memory() -> bool:
    """/proc/meminfo MemAvailable 검사. Jetson 통합 메모리라 LLM cold load의 pinned 영역까지 빠듯."""
    print(f"\n{B}[4/6] 메모리 여유{RST}")
    try:
        with open("/proc/meminfo") as f:
            mem = {}
            for line in f:
                k, _, rest = line.partition(":")
                parts = rest.strip().split()
                if parts:
                    mem[k] = int(parts[0])  # kB
        avail_mb = mem.get("MemAvailable", 0) // 1024
        total_mb = mem.get("MemTotal", 0) // 1024
    except Exception as e:
        warn("/proc/meminfo 조회 실패", repr(e))
        return True  # 차단 사유는 아님

    msg = f"available {avail_mb}MB / total {total_mb}MB"
    if avail_mb >= MIN_AVAIL_MB_RECOMMENDED:
        ok(msg)
        return True
    fail(
        msg + f" — 권장 ≥ {MIN_AVAIL_MB_RECOMMENDED}MB",
        "STT(~500MB) + LLM cold load(~3.5GB + pinned 1.9GB)가 동시 적재되면 CUDA OOM 위험",
        "아래 [5/6]에서 큰 프로세스 안내 — 종료 후 재실행",
    )
    return False


def check_heavy_processes() -> None:
    """GUI 활성 + RSS 상위 프로세스 표시. 강제 종료는 안 함, 안내만."""
    print(f"\n{B}[5/6] GUI / 큰 RSS 프로세스 (수동 종료 권장){RST}")

    # gdm3 활성 여부
    try:
        out = subprocess.run(
            ["systemctl", "is-active", "gdm3"],
            capture_output=True, text=True, timeout=2.0,
        )
        gdm_active = out.stdout.strip() == "active"
    except Exception:
        gdm_active = False

    if gdm_active:
        warn("gdm3 active — GUI 점유 ~500-700MB",
             "측정 시간에 모니터 안 보면 종료 권장")
        print(f"     {Y}sudo systemctl stop gdm3   (복구: sudo systemctl start gdm3){RST}")
    else:
        ok("gdm3 inactive (GUI off)")

    # RSS 상위 프로세스
    try:
        out = subprocess.run(
            ["ps", "-eo", "pid,rss,comm", "--sort=-rss"],
            capture_output=True, text=True, timeout=2.0, check=True,
        )
        lines = out.stdout.strip().split("\n")[1:6]  # top 5
    except Exception:
        return

    info("RSS 상위 5개 — 측정 무관한 무거운 프로세스 있으면 종료 권장:")
    for line in lines:
        parts = line.split(None, 2)
        if len(parts) == 3:
            pid, rss_kb, comm = parts
            rss_mb = int(rss_kb) // 1024
            print(f"       PID {pid:>6}  RSS {rss_mb:>5}MB  {comm}")
    print(f"     {Y}(claude CLI / VSCode Remote 같은 IDE 프로세스가 위에 있으면 종료 후 재시도){RST}")


def check_gpu_advice() -> None:
    print(f"\n{B}[6/6] GPU 점유 사전 확인 (수동){RST}")
    info("측정 정확도를 위해 GR3D < 5% 권장. 다음 명령으로 1~2초 확인:")
    print(f"     {Y}timeout 2 sudo tegrastats --interval 500{RST}")
    info("점유 중이면 다음 후보 종료:")
    print(f"     {Y}- 1호기 메인 음성 파이프라인 (있으면 정지){RST}")
    print(f"     {Y}- YOLO/학습/벤치 등 GPU 프로세스{RST}")


# ─────────────────────────────── main ───────────────────────────────


def main() -> int:
    print(f"{B}=== S14P31D101-301 dry-run 사전 점검 ==={RST}")

    dev_ok = check_devices()
    ol_ok, models = check_ollama()
    model_ok = check_model(models) if ol_ok else False
    mem_ok = check_memory()
    check_heavy_processes()
    check_gpu_advice()

    print()
    blocked = not (dev_ok and ol_ok and model_ok)
    if blocked:
        print(f"{R}점검 실패 항목 있음 — 위 [FAIL] 안내 따라 조치 후 재실행{RST}")
        return 1
    if not mem_ok:
        print(f"{Y}메모리 여유 부족 — 위 [5/6] 안내대로 정리 후 재실행 권장 (LLM cold load OOM 위험){RST}")
        return 2
    print(f"{G}모든 점검 통과 — dry-run 진행 가능{RST}")
    print(f"  다음 명령: {Y}.venv/bin/python -m benchmarks.realtime_bench{RST}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
