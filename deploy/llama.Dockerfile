FROM ubuntu:24.04
ARG TARGETARCH
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates libgomp1 libcurl4t64 && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/llama
RUN case "$TARGETARCH" in \
    arm64) unit=arm64; sha=5553cad3fba35dfd01984113a390e6e1802baf17eea21b81c53fd0cc7c16fd55 ;; \
    amd64) unit=x64; sha=707589aee55524f22241837cf08284d08349dd9223d7adcba17d646b6fb23a19 ;; \
    *) exit 1 ;; esac && \
    curl -fsSL --retry 3 "https://github.com/ggml-org/llama.cpp/releases/download/b13808/llama-b13808-bin-ubuntu-$unit.tar.gz" -o /tmp/bin.tar.gz && \
    echo "$sha  /tmp/bin.tar.gz" | sha256sum -c - && \
    tar -xzf /tmp/bin.tar.gz --strip-components=1 && rm /tmp/bin.tar.gz && ./llama-server --version
USER 10001:10001
ENTRYPOINT ["/opt/llama/llama-server","--host","0.0.0.0","--port","8080","--no-webui","--no-context-shift","--no-cache-prompt","-cram","0","--log-disable","-np","1","-m","/models/qwen.gguf","-a","understory-qwen3"]
