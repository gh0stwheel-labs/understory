#!/bin/sh
# Local CPU stack. Never source deployment secrets or join an existing proxy network.
set -eu
umask 077
mkdir -p .local
export DOMAIN=localhost TRUSTED_PROXY_IP=127.0.0.1 MODEL_PATH="$PWD/.local/qwen.gguf"
export LLAMA_CTX=32768
if [ ! -s .local/local-db-password ]; then
    openssl rand -hex 32 > .local/local-db-password
fi
POSTGRES_PASSWORD=$(cat .local/local-db-password)
export POSTGRES_PASSWORD
stack() {
    docker compose --env-file /dev/null -p understory-local -f compose.local.yaml "$@"
}
if [ "$1" = down ]; then
    stack down
    exit
fi
stack config --quiet
docker info >/dev/null
if [ ! -f "$MODEL_PATH" ]; then
    curl -fL --retry 3 -C - -o "$MODEL_PATH.part" \
        https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/a06e946bb6b655725eafa393f4a9745d460374c9/Qwen3-4B-Instruct-2507-UD-Q4_K_XL.gguf
    file="$MODEL_PATH.part"
else
    file="$MODEL_PATH"
fi
expected=4bbe1f2f8ebe69fad3be8e15d69f220b06448a9dd26f82d7d81cce88ebfc39fd
if [ "$(openssl dgst -sha256 -r < "$file" | cut -d ' ' -f 1)" != "$expected" ]; then
    echo "Bad model checksum. Inspect $file before retrying." >&2
    exit 1
fi
if [ "$file" != "$MODEL_PATH" ]; then mv "$file" "$MODEL_PATH"; fi
chmod a+r "$MODEL_PATH"
stack up --build -d --wait --wait-timeout 300
url=http://127.0.0.1:${LOCAL_PORT:-8787}
curl -fsS --retry 5 --retry-connrefused "$url/readyz"
printf '\nOpen %s/\n' "$url"
