"""Fetch pinned public artifacts and authenticate their SHA-256 before use."""

import hashlib
import os
import platform
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(".local")
ROOT.mkdir(exist_ok=True)
REV = "a06e946bb6b655725eafa393f4a9745d460374c9"
RELEASE = "b13808"
BINARIES = {
    ("Darwin", "arm64"): (
        "macos-arm64",
        "e2c3e96593d392cb60bea0dc953b2e5a6efe00d16dae13a80771da6aee1c81ae",
    ),
    ("Linux", "x86_64"): (
        "ubuntu-x64",
        "707589aee55524f22241837cf08284d08349dd9223d7adcba17d646b6fb23a19",
    ),
    ("Linux", "aarch64"): (
        "ubuntu-arm64",
        "5553cad3fba35dfd01984113a390e6e1802baf17eea21b81c53fd0cc7c16fd55",
    ),
}


def fetch(url: str, path: Path, expected: str) -> None:
    partial = path.with_suffix(".part")
    target = path if path.exists() else partial
    if target == partial:
        subprocess.run(
            ["curl", "-fsSL", "--proto", "=https", "--retry", "3", "-C", "-", "-o", target, url],
            check=True,
        )
    with target.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    if digest != expected:
        raise SystemExit(f"Invalid checksum for {target}. Quarantine it before retrying.")
    if target != path:
        target.replace(path)
    print(path, digest, flush=True)


fetch(
    f"https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/{REV}/Qwen3-4B-Instruct-2507-UD-Q4_K_XL.gguf",
    Path(os.getenv("MODEL_PATH", ".local/qwen.gguf")),
    "4bbe1f2f8ebe69fad3be8e15d69f220b06448a9dd26f82d7d81cce88ebfc39fd",
)
if not os.getenv("LLAMA_SERVER"):
    entry = BINARIES.get((platform.system(), platform.machine()))
    if not entry:
        raise SystemExit("Set LLAMA_SERVER to an installed llama-server b13808 binary.")
    target, sha = entry
    archive = ROOT / "llama.tar.gz"
    fetch(
        f"https://github.com/ggml-org/llama.cpp/releases/download/{RELEASE}/llama-{RELEASE}-bin-{target}.tar.gz",
        archive,
        sha,
    )
    if not (ROOT / f"llama-{RELEASE}/llama-server").exists():
        with tarfile.open(archive) as file:
            file.extractall(ROOT, filter="data")
if platform.system() == "Darwin":
    subprocess.run(["clang", "scripts/footprint.c", "-o", ".local/footprint"], check=True)
