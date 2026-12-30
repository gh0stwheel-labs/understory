# Hetzner with Dokploy

Use a Docker Compose resource with Git as the source and `./compose.dokploy.yaml` as the file. This variant targets the shared external `dokploy-network`. Only the web app joins that network. PostgreSQL and llama.cpp stay on the project-private internal network. Use a dedicated trusted host. Check the effective Compose definition after Dokploy applies routing. Do not deploy the standalone Caddy stack on the same ports.

## Host preparation

Place the pinned model outside the Git checkout on the deployment host. With Python 3.12 and curl installed, run these commands from a trusted checkout as a user who owns the destination directory.

```sh
mkdir -p /srv/understory
MODEL_PATH=/srv/understory/qwen.gguf LLAMA_SERVER=container python3.12 scripts/download.py
chmod 644 /srv/understory/qwen.gguf
```

The installer verifies the registered digest. Setting LLAMA_SERVER skips the native binary download. The image supplies the CPU server. The file must be readable by UID 10001. Check free disk, RAM and CPU on the actual host before deciding concurrency.

## Application

1. Set DOMAIN to the bare hostname, MODEL_PATH to the absolute path above and POSTGRES_PASSWORD to a fresh URL-safe secret in the Dokploy environment. Set TRUSTED_PROXY_IP to the verified address from which Traefik connects to this container. Never trust all forwarded headers. Recheck after proxy recreation, as the IP can change and affect per-client rate limits.
2. Keep one app replica and one worker. Keep the project identifier stable for the PostgreSQL volume. Leave BOT_TOKEN unset and UNDERSTORY_LANGFUSE at 0 unless separately configured.
3. Point the DNS record at the server. In Domains select app, HTTP container port 8000, path / and HTTPS with a certificate. Set the proxy request body limit to 3 MB to match the standalone gateway. Publish no host ports for the stack.
4. Check the effective service networks, volume mount and health checks. Verify /healthz and /readyz over HTTPS, then run `PUBLIC_URL=https://YOUR_DOMAIN make smoke` from a prepared workstation. Confirm that two clients have independent rate limits and that a forged forwarding header cannot change client identity.
5. Test a short synthetic upload, deletion, model latency and memory before admitting traffic. A redeploy clears in-memory sessions and pending jobs. Roll back by selecting the previous Git revision with its corresponding configuration and weight digest. Preserve pg_data.

See [Dokploy networks and architecture](https://docs.dokploy.com/docs/core/architecture) and [domain routing](https://docs.dokploy.com/docs/core/domains/others).
