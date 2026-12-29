"""Start the pinned local Qwen server and measure process launch to readiness."""

import json
import os
import subprocess
import time
import urllib.request
from pathlib import Path

port = int(os.getenv("LLAMA_PORT", "18089"))
ctx = int(os.getenv("LLAMA_CTX", "16384"))
binary = os.getenv("LLAMA_SERVER", ".local/llama-b13808/llama-server")
model = os.getenv("MODEL_PATH", ".local/qwen.gguf")
args = [
    binary,
    "-m",
    model,
    "-a",
    "understory-qwen3",
    "-c",
    str(ctx),
    "-np",
    "1",
    "--host",
    "127.0.0.1",
    "--port",
    str(port),
    "--no-webui",
    "--no-cache-prompt",
    "--no-context-shift",
    "-cram",
    "0",
    "--log-disable",
    "-ngl",
    os.getenv("GPU_LAYERS", "auto"),
]
start = time.monotonic()
with subprocess.Popen(args) as server:
    try:
        for _ in range(1200):
            if server.poll() is not None:
                raise SystemExit("Server exited before becoming ready")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as r:
                    if r.status == 200:
                        break
            except OSError:
                time.sleep(0.05)
        else:
            raise SystemExit("Server startup timeout")
        stats = {"cold_start_ms": (time.monotonic() - start) * 1000, "pid": server.pid, "ctx": ctx}
        Path(".local/server.json").write_text(json.dumps(stats))
        print(stats, flush=True)
        server.wait()
    finally:
        server.terminate()
