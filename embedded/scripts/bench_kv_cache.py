#!/usr/bin/env python3
"""S14P31D101-297 경로 1 — KV 캐시 시나리오 검증 측정 스크립트.

시나리오:
    a1  KEEP_ALIVE=0, 짧은 prompt 100회 (시연 조건)
    a2  KEEP_ALIVE=5m, 짧은 prompt 100회 (138 워치독 임계값 적정성 검증 입력)
    b   CTX 4096 풀 채움 단일 호출 (fixture 의존)
    c   prompt_v3 + perception 10객체 + 다단계 명령 (fixture 의존)

마스터: embedded/docs/297_OOM_마진확보_경로.md §4
Plan:   tasks/todo.md (로컬)
"""

from __future__ import annotations

import argparse
import atexit
import json
import re
import signal
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

# 경로 상수
SCRIPT_PATH = Path(__file__).resolve()
EMBEDDED_DIR = SCRIPT_PATH.parent.parent
REPO_ROOT = EMBEDDED_DIR.parent
RESULTS_DIR = EMBEDDED_DIR / "results"
RESULTS_RAW_DIR = RESULTS_DIR / "raw"
TEGRASTATS_LOG_DIR = EMBEDDED_DIR / "llm" / "test" / "logs"
FIXTURES_PATH = EMBEDDED_DIR / "llm" / "fixtures" / "kv_cache_inputs.json"

# llm 패키지 정식 import 경로 확보 (run_acceptance_server.py와 동일 컨벤션)
sys.path.insert(0, str(EMBEDDED_DIR))

import httpx  # noqa: E402

# 합격 기준 (마스터 §4 + 추가 항목)
PASS_RAM_PEAK_MB_MAX = 6500
PASS_KV_DELTA_MB_MAX = 500
PASS_UNLOAD_BASELINE_DELTA_MB_MAX = 200
BASELINE_STD_MARGINAL_MB = 50  # baseline 신뢰성 임계값
IDLE_WINDOW_SECONDS = 30  # idle baseline 측정 길이 (시스템 데몬 변동 2~3 사이클 커버)

# 기본값
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 11434
DEFAULT_MODEL = "qwen2.5:7b-instruct-q4_K_M"
DEFAULT_REPEAT = 100
DEFAULT_NUM_CTX = 4096

# tegrastats 정규식 (JetPack 6.2)
_TS_TIME_RE = re.compile(r"^(\d{2}-\d{2}-\d{4} \d{2}:\d{2}:\d{2})")
_TS_RAM_RE = re.compile(r"RAM\s+(\d+)/(\d+)MB")
_TS_SWAP_RE = re.compile(r"SWAP\s+(\d+)/(\d+)MB")
_TS_GR3D_RE = re.compile(r"GR3D_FREQ\s+(\d+)%")
_TS_TJ_RE = re.compile(r"tj@(\d+(?:\.\d+)?)C")

# 전역 정리 대상
_TEGRASTATS_PROC: Optional[subprocess.Popen] = None


# ─────────────────────────────────────────────────────────────
# 정리 / 시그널 / 안전장치
# ─────────────────────────────────────────────────────────────

def _kill_tegrastats() -> None:
    """tegrastats 백그라운드 안전 종료. atexit + signal 공통."""
    global _TEGRASTATS_PROC
    proc = _TEGRASTATS_PROC
    if proc is None:
        return
    if proc.poll() is not None:
        _TEGRASTATS_PROC = None
        return
    try:
        subprocess.run(["sudo", "-n", "kill", "-INT", str(proc.pid)],
                       check=False, timeout=5)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            print("[cleanup] tegrastats SIGINT 무반응 → SIGKILL", file=sys.stderr)
            subprocess.run(["sudo", "-n", "kill", "-KILL", str(proc.pid)],
                           check=False, timeout=5)
            proc.wait(timeout=5)
    except Exception as e:
        print(f"[cleanup] tegrastats 정리 예외: {e}", file=sys.stderr)
    finally:
        _TEGRASTATS_PROC = None


def _signal_handler(signum: int, frame) -> None:
    print(f"\n[signal] {signum} 수신 — 정리 후 종료", file=sys.stderr)
    _kill_tegrastats()
    sys.exit(130 if signum == signal.SIGINT else 143)


atexit.register(_kill_tegrastats)
signal.signal(signal.SIGINT, _signal_handler)
signal.signal(signal.SIGTERM, _signal_handler)


def _abort(reason: str, details: dict, ts: str) -> None:
    """abort 로그 저장 후 exit 2."""
    log_path = RESULTS_RAW_DIR / f"abort_{ts}.log"
    payload = {
        "ts": ts,
        "ts_iso": datetime.now(timezone.utc).isoformat(),
        "reason": reason,
        "details": details,
    }
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
    except Exception as e:
        print(f"[abort] 로그 저장 실패: {e}", file=sys.stderr)
    print(f"\n[abort] {reason}", file=sys.stderr)
    print(f"[abort] 상세:\n{json.dumps(details, ensure_ascii=False, indent=2)}",
          file=sys.stderr)
    print(f"[abort] 로그: {log_path}", file=sys.stderr)
    sys.exit(2)


def _check_sudo_for_tegrastats() -> bool:
    try:
        r = subprocess.run(["sudo", "-n", "true"], capture_output=True, timeout=3)
        return r.returncode == 0
    except Exception:
        return False


def _gdm3_state() -> str:
    r = subprocess.run(["systemctl", "is-active", "gdm3"],
                       capture_output=True, text=True, timeout=5)
    return (r.stdout or r.stderr).strip()


def _check_gui_inactive(ts: str) -> None:
    """gdm3 inactive 확인. transition 보호 위해 5초 대기 후 재확인."""
    s1 = _gdm3_state()
    if s1 == "inactive":
        return
    print(f"[preflight] gdm3={s1} — 5초 대기 후 재확인 (transition 보호)",
          file=sys.stderr)
    time.sleep(5)
    s2 = _gdm3_state()
    if s2 == "inactive":
        return
    _abort(
        reason="GUI(gdm3) active 상태에서 측정 시도. 130 baseline 조건 위반.",
        details={
            "gdm3_first_check": s1,
            "gdm3_second_check": s2,
            "next_action": (
                "sudo systemctl stop gdm3 후 재시도 "
                "(작업 완료 후 sudo systemctl start gdm3 로 복구). 공용 장비 원칙."
            ),
        },
        ts=ts,
    )


def _check_ollama_model(model: str, ts: str) -> str:
    try:
        r = subprocess.run(["ollama", "list"], capture_output=True, text=True,
                           timeout=10)
    except FileNotFoundError:
        _abort("ollama 바이너리 없음.",
               {"next_action": "ollama 설치 후 재시도"}, ts)
    if model not in r.stdout:
        _abort(
            f"모델 '{model}'을 찾을 수 없음.",
            {"ollama_list": r.stdout[:2000],
             "next_action": f"ollama pull {model} 실행 후 재시도"},
            ts,
        )
    return r.stdout


def _systemctl_show_ollama_env() -> dict:
    try:
        r = subprocess.run(["systemctl", "show", "ollama", "-p", "Environment"],
                           capture_output=True, text=True, timeout=5)
        line = r.stdout.strip()
        env: dict[str, str] = {}
        if line.startswith("Environment="):
            parts = line[len("Environment="):].split()
            for kv in parts:
                if "=" in kv:
                    k, v = kv.split("=", 1)
                    env[k] = v
        return env
    except Exception:
        return {}


def _git_head() -> str:
    try:
        r = subprocess.run(["git", "rev-parse", "HEAD"],
                           capture_output=True, text=True, timeout=5,
                           cwd=str(REPO_ROOT))
        return r.stdout.strip()
    except Exception:
        return ""


# ─────────────────────────────────────────────────────────────
# tegrastats
# ─────────────────────────────────────────────────────────────

def _start_tegrastats(log_path: Path) -> Optional[subprocess.Popen]:
    """sudo tegrastats --interval 1000 --logfile <path> 백그라운드 시작."""
    global _TEGRASTATS_PROC
    cmd = ["sudo", "-n", "tegrastats", "--interval", "1000",
           "--logfile", str(log_path)]
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                                stderr=subprocess.PIPE)
    except Exception as e:
        print(f"[tegrastats] 시작 실패: {e}", file=sys.stderr)
        return None
    time.sleep(0.7)
    if proc.poll() is not None:
        err = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        print(f"[tegrastats] 즉시 종료: {err}", file=sys.stderr)
        return None
    _TEGRASTATS_PROC = proc
    return proc


def _parse_tegrastats(log_path: Path) -> list[dict]:
    samples: list[dict] = []
    if not log_path.exists():
        return samples
    for line in log_path.read_text(errors="replace").splitlines():
        m = _TS_TIME_RE.match(line)
        if not m:
            continue
        try:
            # tegrastats는 시스템 LOCAL time으로 기록. mktime으로 epoch 변환해야
            # time.time()(UTC epoch)과 동일 시간축에서 슬라이싱 가능.
            # (이전 버그: tzinfo=timezone.utc로 강제하여 KST 9시간 오프셋)
            naive = datetime.strptime(m.group(1), "%m-%d-%Y %H:%M:%S")
            wall_ts = time.mktime(naive.timetuple())
        except ValueError:
            continue
        ram = _TS_RAM_RE.search(line)
        swap = _TS_SWAP_RE.search(line)
        gr3d = _TS_GR3D_RE.search(line)
        tj = _TS_TJ_RE.search(line)
        samples.append({
            "wall_ts": wall_ts,
            "ram_used_mb": int(ram.group(1)) if ram else None,
            "ram_total_mb": int(ram.group(2)) if ram else None,
            "swap_used_mb": int(swap.group(1)) if swap else None,
            "gr3d_pct": int(gr3d.group(1)) if gr3d else None,
            "tj_c": float(tj.group(1)) if tj else None,
        })
    return samples


def _slice_window(samples: list[dict], wall_start: float, wall_end: float) -> list[dict]:
    return [s for s in samples if wall_start <= s["wall_ts"] <= wall_end]


def _summarize(samples: list[dict]) -> dict:
    if not samples:
        return {"samples": 0}
    rams = [s["ram_used_mb"] for s in samples if s["ram_used_mb"] is not None]
    gr3ds = [s["gr3d_pct"] for s in samples if s["gr3d_pct"] is not None]
    swaps = [s["swap_used_mb"] for s in samples if s["swap_used_mb"] is not None]
    tjs = [s["tj_c"] for s in samples if s["tj_c"] is not None]
    return {
        "samples": len(samples),
        "ram_used_peak_mb": max(rams) if rams else None,
        "ram_used_min_mb": min(rams) if rams else None,
        "ram_used_avg_mb": round(statistics.mean(rams)) if rams else None,
        "ram_used_std_mb": round(statistics.pstdev(rams), 1) if len(rams) > 1 else 0.0,
        "gr3d_peak_pct": max(gr3ds) if gr3ds else None,
        "gr3d_avg_pct": round(statistics.mean(gr3ds)) if gr3ds else None,
        "swap_peak_mb": max(swaps) if swaps else None,
        "tj_peak_c": max(tjs) if tjs else None,
    }


# ─────────────────────────────────────────────────────────────
# Ollama 호출
# ─────────────────────────────────────────────────────────────

def _ollama_url(host: str, port: int) -> str:
    return f"http://{host}:{port}/api/chat"


def _ns_to_ms(ns: Optional[int]) -> Optional[int]:
    return None if ns is None else int(ns / 1_000_000)


def _ollama_chat(client: httpx.Client, url: str, model: str,
                 system: str, user: str, keep_alive: Any,
                 timeout: float, num_ctx: int = DEFAULT_NUM_CTX) -> dict:
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.1, "num_predict": 100, "num_ctx": num_ctx},
        "keep_alive": keep_alive,
    }
    t_send_mono = time.monotonic()
    t_send_wall = time.time()
    resp = client.post(url, json=payload, timeout=timeout)
    t_recv_mono = time.monotonic()
    t_recv_wall = time.time()
    resp.raise_for_status()
    body = resp.json()
    return {
        "t_send_mono": t_send_mono,
        "t_recv_mono": t_recv_mono,
        "wall_send": t_send_wall,
        "wall_recv": t_recv_wall,
        "duration_ms": int((t_recv_mono - t_send_mono) * 1000),
        "prompt_eval_count": body.get("prompt_eval_count"),
        "eval_count": body.get("eval_count"),
        "load_duration_ms": _ns_to_ms(body.get("load_duration")),
        "prompt_eval_duration_ms": _ns_to_ms(body.get("prompt_eval_duration")),
        "eval_duration_ms": _ns_to_ms(body.get("eval_duration")),
        "total_duration_ms": _ns_to_ms(body.get("total_duration")),
        "created_at": body.get("created_at"),
        "raw_content_chars": len(body.get("message", {}).get("content", "")),
    }


def _force_unload(client: httpx.Client, url: str, model: str) -> None:
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "."}],
        "stream": False,
        "keep_alive": 0,
        "options": {"num_predict": 1},
    }
    try:
        client.post(url, json=payload, timeout=30.0)
    except Exception as e:
        print(f"[unload] 강제 언로드 호출 실패 (무시): {e}", file=sys.stderr)


def _wait_for_unload(host: str, port: int, timeout_s: float = 30.0) -> bool:
    """ollama ps 결과가 비어있을 때까지 polling."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout_s:
        try:
            r = subprocess.run(["ollama", "ps"], capture_output=True,
                               text=True, timeout=5)
            lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
            # 헤더만 있고 데이터 없음 → 언로드 완료
            if len(lines) <= 1:
                return True
        except Exception:
            pass
        time.sleep(1)
    return False


# ─────────────────────────────────────────────────────────────
# 시나리오
# ─────────────────────────────────────────────────────────────

SHORT_SYSTEM = "You are a helpful assistant. Always reply in JSON."
SHORT_USER = "Reply with {\"ok\": true}."


def _load_fixtures() -> dict:
    if not FIXTURES_PATH.exists():
        return {}
    try:
        return json.loads(FIXTURES_PATH.read_text())
    except Exception as e:
        print(f"[fixtures] 로드 실패: {e}", file=sys.stderr)
        return {}


def _scenario_short(client: httpx.Client, url: str, model: str, repeat: int,
                    keep_alive: Any, first_timeout: float, call_timeout: float) -> dict:
    """a1·a2 공통: 짧은 prompt 반복."""
    calls = []
    for i in range(repeat):
        timeout = first_timeout if i == 0 else call_timeout
        try:
            c = _ollama_chat(client, url, model,
                             SHORT_SYSTEM, SHORT_USER, keep_alive, timeout)
            c["i"] = i
            calls.append(c)
            if (i + 1) % 10 == 0 or i == 0:
                pe = c.get("prompt_eval_count")
                d = c.get("duration_ms")
                print(f"  [{i+1}/{repeat}] prompt_eval={pe} duration={d}ms",
                      flush=True)
        except Exception as e:
            calls.append({"i": i, "error": str(e), "wall_send": time.time()})
            print(f"  [{i+1}/{repeat}] FAIL: {e}", file=sys.stderr)
    return {"calls": calls}


def _scenario_b(client: httpx.Client, url: str, model: str,
                fixtures: dict, keep_alive: Any, first_timeout: float) -> dict:
    payload = fixtures.get("scenario_b")
    if payload is None:
        return {"error": "fixture scenario_b 없음 — T2 작업 필요"}
    system = payload.get("system", SHORT_SYSTEM)
    user = payload["user"]
    c = _ollama_chat(client, url, model, system, user, keep_alive, first_timeout)
    c["i"] = 0
    return {"calls": [c],
            "fixture_user_chars": len(user),
            "fixture_system_chars": len(system)}


def _scenario_c(client: httpx.Client, url: str, model: str,
                fixtures: dict, keep_alive: Any, first_timeout: float) -> dict:
    payload = fixtures.get("scenario_c")
    if payload is None:
        return {"error": "fixture scenario_c 없음 — T2 작업 필요"}
    system = payload.get("system", SHORT_SYSTEM)
    if payload.get("use_prompt_v3"):
        try:
            from llm.prompt_v3 import SYSTEM_PROMPT_V3
            system = SYSTEM_PROMPT_V3
        except Exception as e:
            print(f"[scenario_c] prompt_v3 import 실패 → fixture system 사용: {e}",
                  file=sys.stderr)
    user = payload["user"]
    c = _ollama_chat(client, url, model, system, user, keep_alive, first_timeout)
    c["i"] = 0
    return {"calls": [c],
            "fixture_user_chars": len(user),
            "fixture_system_chars": len(system)}


# ─────────────────────────────────────────────────────────────
# 합격 판정 (스크립트 1차 — T5에서 수동 재검증)
# ─────────────────────────────────────────────────────────────

def _verdict(scen: dict, baseline_idle_mb: Optional[int],
             baseline_idle_std_mb: Optional[float]) -> str:
    teg = scen.get("tegrastats_window") or {}
    peak = teg.get("ram_used_peak_mb")
    unload_summary = (scen.get("unload_window") or {}).get("tegrastats_summary") or {}
    unload_avg = unload_summary.get("ram_used_avg_mb")

    flags: list[str] = []

    if peak is None:
        flags.append("NO_TEGRASTATS")
    elif peak >= PASS_RAM_PEAK_MB_MAX:
        flags.append(f"RAM_PEAK_FAIL({peak}MB)")

    if baseline_idle_mb is not None and unload_avg is not None:
        if unload_avg > baseline_idle_mb + PASS_UNLOAD_BASELINE_DELTA_MB_MAX:
            flags.append(
                f"UNLOAD_RESIDUAL_FAIL(unload_avg={unload_avg}MB, "
                f"baseline={baseline_idle_mb}MB)"
            )

    if baseline_idle_std_mb is not None and baseline_idle_std_mb > BASELINE_STD_MARGINAL_MB:
        flags.append(f"MARGINAL_BASELINE(std={baseline_idle_std_mb}MB)")

    calls = scen.get("calls") or []
    err_count = sum(1 for c in calls if c.get("error"))
    if err_count > 0:
        flags.append(f"CALL_ERROR_{err_count}")

    if not flags:
        return "PASS"
    if any(f.startswith(("RAM_PEAK_FAIL", "UNLOAD_RESIDUAL_FAIL")) for f in flags):
        return f"FAIL ({'; '.join(flags)})"
    return f"MARGINAL ({'; '.join(flags)})"


# ─────────────────────────────────────────────────────────────
# 메인
# ─────────────────────────────────────────────────────────────

def parse_args():
    p = argparse.ArgumentParser(description="S14P31D101-297 KV 캐시 시나리오 검증")
    p.add_argument("--scenario", choices=["a1", "a2", "b", "c", "all"], default="all")
    p.add_argument("--output", default=None,
                   help="결과 JSON 경로 (기본: results/kv_cache_bench_<TS>.json)")
    p.add_argument("--host", default=DEFAULT_HOST)
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--repeat", type=int, default=DEFAULT_REPEAT,
                   help="a1/a2 반복 횟수")
    p.add_argument("--cooldown", type=float, default=30.0,
                   help="시나리오 간 cooldown 초 (모델 언로드 polling 상한)")
    p.add_argument("--first-call-timeout", type=float, default=120.0,
                   help="첫 호출 timeout (cold load 대비)")
    p.add_argument("--call-timeout", type=float, default=60.0,
                   help="이후 호출 timeout")
    p.add_argument("--no-tegrastats", action="store_true",
                   help="tegrastats 로깅 비활성 (디버그)")
    p.add_argument("--skip-gui-check", action="store_true",
                   help="(위험) GUI active 검사 우회 — 디버그 전용")
    p.add_argument("--dry-run", action="store_true",
                   help="repeat=1, cooldown=5s 축소")
    return p.parse_args()


def main():
    args = parse_args()
    if args.dry_run:
        args.repeat = 1
        args.cooldown = 5.0

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")

    # 디렉토리 사전 생성 (abort 로그 저장 가능 상태 우선 확보)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    RESULTS_RAW_DIR.mkdir(parents=True, exist_ok=True)
    TEGRASTATS_LOG_DIR.mkdir(parents=True, exist_ok=True)

    # Pre-flight
    if args.skip_gui_check:
        print("[preflight] GUI 검사 우회 (--skip-gui-check)", file=sys.stderr)
    else:
        _check_gui_inactive(ts)

    ollama_list_out = _check_ollama_model(args.model, ts)

    use_tegrastats = not args.no_tegrastats
    if use_tegrastats and not _check_sudo_for_tegrastats():
        _abort(
            "sudo -n 권한 없음 (tegrastats 백그라운드 시작 불가).",
            {"next_action": (
                "sudo -v 로 자격 갱신 후 재시도. "
                "또는 --no-tegrastats 로 시스템 측정 우회 (RAM 데이터 없음)."
            )},
            ts,
        )

    # tegrastats 시작
    teg_log: Optional[Path] = None
    if use_tegrastats:
        teg_log = TEGRASTATS_LOG_DIR / f"tegrastats_297_{ts}.log"
        proc = _start_tegrastats(teg_log)
        if proc is None:
            _abort("tegrastats 시작 실패.",
                   {"log_path": str(teg_log)}, ts)
        time.sleep(3)  # 안정화

    # idle baseline 윈도 (30초 — 시스템 데몬 변동 2~3 사이클 커버)
    idle_window = {"wall_start": time.time(), "mono_start": time.monotonic()}
    print(f"\n[idle] {IDLE_WINDOW_SECONDS}초 idle baseline 측정", flush=True)
    time.sleep(IDLE_WINDOW_SECONDS)
    idle_window["wall_end"] = time.time()
    idle_window["mono_end"] = time.monotonic()

    fixtures = _load_fixtures()
    url = _ollama_url(args.host, args.port)
    scenario_ids = ["a1", "a2", "b", "c"] if args.scenario == "all" else [args.scenario]

    report = {
        "meta": {
            "ticket": "S14P31D101-297",
            "phase": "경로1",
            "ts": ts,
            "started_at_iso": datetime.now(timezone.utc).isoformat(),
            "host": f"{args.host}:{args.port}",
            "model": args.model,
            "ollama_env": _systemctl_show_ollama_env(),
            "tegrastats_log": str(teg_log) if teg_log else None,
            "git_head": _git_head(),
            "args": vars(args),
            "ollama_list_excerpt": ollama_list_out[:1000],
        },
        "idle_window": idle_window,
        "scenarios": {},
        "baseline_idle_mb": None,
        "baseline_idle_std_mb": None,
        "baseline_verdict": None,
    }

    with httpx.Client() as client:
        for sid in scenario_ids:
            print(f"\n=== 시나리오 {sid} 시작 ===", flush=True)
            print(f"[{sid}] cooldown ({args.cooldown}s) — 모델 언로드 polling",
                  flush=True)
            ok = _wait_for_unload(args.host, args.port, timeout_s=args.cooldown)
            if not ok:
                print(f"[{sid}] cooldown timeout — 진행 (이전 모델 잔존 가능)",
                      file=sys.stderr)

            scen: dict = {"wall_start": time.time(),
                          "mono_start": time.monotonic()}
            try:
                if sid in ("a1", "a2"):
                    keep_alive = 0 if sid == "a1" else "5m"
                    out = _scenario_short(client, url, args.model, args.repeat,
                                          keep_alive, args.first_call_timeout,
                                          args.call_timeout)
                elif sid == "b":
                    out = _scenario_b(client, url, args.model, fixtures,
                                      keep_alive=0,
                                      first_timeout=args.first_call_timeout)
                elif sid == "c":
                    out = _scenario_c(client, url, args.model, fixtures,
                                      keep_alive=0,
                                      first_timeout=args.first_call_timeout)
                else:
                    out = {"error": f"unknown scenario {sid}"}
            except Exception as e:
                out = {"error": f"시나리오 예외: {e}"}

            scen["wall_end"] = time.time()
            scen["mono_end"] = time.monotonic()

            # unload 강제 + 완료 시점 명시 기록 + 잔존 측정 윈도 (10s)
            unload_window: dict[str, Any] = {}
            if sid in ("a2", "b", "c"):
                unload_window["force_unload_sent_wall"] = time.time()
                unload_window["force_unload_sent_mono"] = time.monotonic()
                _force_unload(client, url, args.model)
            unload_done_ok = _wait_for_unload(args.host, args.port, timeout_s=15.0)
            unload_window["wait_for_unload_completed"] = unload_done_ok
            unload_window["unload_done_wall"] = time.time()
            unload_window["unload_done_mono"] = time.monotonic()
            # 잔존 측정 시작 = unload 완료 시점
            unload_window["wall_start"] = unload_window["unload_done_wall"]
            unload_window["mono_start"] = unload_window["unload_done_mono"]
            print(f"[{sid}] unload 완료(ok={unload_done_ok}) → 10초 잔존 측정",
                  flush=True)
            time.sleep(10)
            unload_window["wall_end"] = time.time()
            unload_window["mono_end"] = time.monotonic()

            scen.update(out)
            scen["unload_window"] = unload_window
            report["scenarios"][sid] = scen
            print(f"=== 시나리오 {sid} 종료 ===", flush=True)

    # tegrastats 정지
    if use_tegrastats:
        _kill_tegrastats()
        time.sleep(1)
        all_samples = _parse_tegrastats(teg_log)  # type: ignore
        report["meta"]["tegrastats_total_samples"] = len(all_samples)

        idle_samples = _slice_window(all_samples,
                                     idle_window["wall_start"],
                                     idle_window["wall_end"])
        idle_summary = _summarize(idle_samples)
        report["idle_window"]["tegrastats_summary"] = idle_summary
        baseline_idle_mb = idle_summary.get("ram_used_avg_mb")
        baseline_idle_std_mb = idle_summary.get("ram_used_std_mb")
        report["baseline_idle_mb"] = baseline_idle_mb
        report["baseline_idle_std_mb"] = baseline_idle_std_mb
        report["baseline_verdict"] = (
            "MARGINAL_BASELINE"
            if (baseline_idle_std_mb is not None
                and baseline_idle_std_mb > BASELINE_STD_MARGINAL_MB)
            else "RELIABLE"
        )

        for sid, scen in report["scenarios"].items():
            scen_samples = _slice_window(all_samples,
                                         scen["wall_start"], scen["wall_end"])
            scen["tegrastats_window"] = _summarize(scen_samples)
            unload = scen.get("unload_window") or {}
            unload_samples = _slice_window(all_samples,
                                           unload.get("wall_start", 0),
                                           unload.get("wall_end", 0))
            unload["tegrastats_summary"] = _summarize(unload_samples)
            scen["unload_window"] = unload

        for sid, scen in report["scenarios"].items():
            scen["verdict"] = _verdict(scen, baseline_idle_mb, baseline_idle_std_mb)

    # 저장
    output_path = (Path(args.output) if args.output
                   else RESULTS_DIR / f"kv_cache_bench_{ts}.json")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\n[done] 결과 저장: {output_path}", flush=True)
    if teg_log:
        print(f"[done] tegrastats 로그: {teg_log}", flush=True)


if __name__ == "__main__":
    main()
