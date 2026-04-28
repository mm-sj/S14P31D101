#!/usr/bin/env bash

set -euo pipefail

export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-0}"

python - <<'PY'
import shutil
import subprocess
import sys

print("[python]")
print("  executable:", sys.executable)
print("  version   :", sys.version.replace("\n", " "))

try:
    import torch
except Exception as exc:
    raise SystemExit(f"[error] torch import failed: {exc}") from exc

print()
print("[torch]")
print("  version       :", torch.__version__)
print("  cuda available:", torch.cuda.is_available())
if torch.cuda.is_available():
    print("  device count  :", torch.cuda.device_count())
    print("  device 0      :", torch.cuda.get_device_name(0))
else:
    raise SystemExit("[error] CUDA is not available")

try:
    import lerobot
except Exception as exc:
    raise SystemExit(f"[error] lerobot import failed: {exc}") from exc

print()
print("[lerobot]")
print("  module:", getattr(lerobot, "__file__", "(unknown)"))

print()
print("[commands]")
for name in ["lerobot-train", "huggingface-cli"]:
    path = shutil.which(name)
    print(f"  {name}: {path or 'MISSING'}")
    if path is None:
        raise SystemExit(f"[error] command not found: {name}")

print()
print("[huggingface]")
proc = subprocess.run(
    ["huggingface-cli", "whoami"],
    text=True,
    stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT,
)
if proc.returncode != 0:
    print(proc.stdout.strip())
    raise SystemExit("[error] huggingface-cli login 이 필요합니다.")
print(proc.stdout.strip())

print()
print("OK")
PY

