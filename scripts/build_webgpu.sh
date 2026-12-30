#!/bin/sh
# Optional rebuild on Apple Silicon with Docker and npm after make setup.
# Run from the repository root. Leave the shipped assets untouched for comparison.
set -eu
live="$PWD/understory/static/live"
mkdir -p "$PWD/.local"
build=$(mktemp -d "$PWD/.local/webgpu-build.XXXXXXXX")
(
  cd "$build"
  npm install --ignore-scripts --no-fund --no-audit @wllama/wllama@4.1.0 hash-wasm@4.12.0
  cp -R node_modules/@wllama/wllama runtime
  cmp runtime/esm/index.min.js "$live/wllama.js"
  cmp node_modules/hash-wasm/dist/sha256.umd.min.js "$live/sha256.js"
  curl -fsSL https://codeload.github.com/ggml-org/llama.cpp/tar.gz/08c00f2becc85024ef5cb4d705e402bf9a65b0a0 -o llama.tgz
  curl -fsSL https://github.com/google/dawn/releases/download/v20260317.182325/emdawnwebgpu_pkg-v20260317.182325.zip -o emdawn.zip
  shasum -a 256 -c - <<'SUMS'
e5dba5c3333fcb8cf34e0f2412b71e1995c8ce00c380826edd31f2e0b10ea83a  llama.tgz
8dcae86c630d76b6794b271c6572becba36f4237d132bee121a56638c3d76575  emdawn.zip
SUMS
  mkdir -p runtime/llama.cpp runtime/out
  tar -xzf llama.tgz -C runtime/llama.cpp --strip-components 1
  unzip -q emdawn.zip -d runtime
)
.venv/bin/python - "$build/runtime" <<'PY'
import json
import sys
from hashlib import sha256
from pathlib import Path


def patch(source):
    text = source.read_text()
    if sha256(text.encode()).hexdigest() != "c8d80b62f4f61a1eaa1cd9c5d9a7316e77f9f92ec1decbbe687e23d2b9bf1d16":
        raise ValueError("Expected pristine pinned llama.cpp")
    profile = json.loads(Path("understory/static/live/labels.json").read_text())
    ids = ", ".join(map(str, profile["token_ids"]))
    # get_token_probabilities already computes probabilities for the entire vocabulary.
    # Append the required labels missing from top-n. No re-ranking or softmax modification.
    anchor = "            std::vector<llama_token_data> cur = get_token_probabilities(ctx_tgt, idx, n_probs_request);"
    end = text.index("\n        }\n    }", text.index(anchor))
    extra = """
            if (!llama_get_causal_attn(ctx_tgt) && n_probs_request >= 256) {
                static const std::unordered_set<llama_token> labels = {LABEL_IDS};
                for (size_t i = n_probs; i < max_probs; ++i) {
                    if (labels.count(cur[i].id)) {
                        result.probs.push_back({cur[i].id, common_token_to_piece(ctx_tgt, cur[i].id, special), cur[i].p});
                    }
                }
            }""".replace("LABEL_IDS", ids)
    source.write_text("#include <unordered_set>\n" + text[:end] + extra + text[end:])


base = Path(sys.argv[1])
patch(base / "llama.cpp/tools/server/server-context.cpp")
# The source archive lacks git metadata. Match wllama 4.1.0's worker version.
cmake = base / "CMakeLists.txt"
text = cmake.read_text()
cmake.write_text(
    text[:text.index("execute_process(COMMAND git")]
    + "set(LIBLLAMA_BUILD_NUMBER 13358)\nset(LIBLLAMA_COMMIT 08c00f2)\n"
    + text[text.index("set_source_files_properties(cpp/wllama.cpp"):]
)
PY
cd "$build/runtime"
docker run --rm --network none -v "$PWD:/inputs:ro" -v "$PWD/out:/out" -w /source \
  emscripten/emsdk:4.0.20-arm64@sha256:9bcd8da83ba146da138119daa6a8a5ced30d99610a3cc8755c183f5b929c4af5 bash -ec '
  cp -R /inputs/{llama.cpp,emdawnwebgpu_pkg,cpp,CMakeLists.txt,scripts,package.json} .
  emcmake cmake -S . -B build -DEMSCRIPTEN_SYSTEM_PROCESSOR=wasm -DLLAMA_WASM_MEM64=OFF \
    -DGGML_RPC=ON -DGGML_WEBGPU=ON -DGGML_WEBGPU_JSPI=ON -DEMDAWNWEBGPU_DIR=/source/emdawnwebgpu_pkg
  cmake --build build --target wllama -j5
  node scripts/pack_wasm.js build/wllama.wasm /out/td.wasm
'
shasum -a 256 "$PWD/out/td.wasm" "$live/td.wasm"
