"""Check the live local surface, including ownership and immediate deletion."""

import os

import httpx

base = os.getenv("PUBLIC_URL", "http://127.0.0.1:8000")
with httpx.Client(base_url=base, trust_env=False, follow_redirects=True) as client:
    for route in (
        "/healthz",
        "/readyz",
        "/demo",
        "/demo/mixed",
        "/demo/finance",
        "/demo/rental",
        "/",
        "/upload",
        "/ontology",
        "/demo/finance?view=actions&lang=en",
    ):
        r = client.get(route)
        print(route, r.status_code)
        r.raise_for_status()
    csrf = client.get("/session").raise_for_status().json()["csrf"]
    # httpx enforces HTTPS even for localhost Secure cookies. This explicit binding
    # is confined to this test client and never changes the server cookie flags.
    client.headers["cookie"] = "; ".join(f"{x.name}={x.value}" for x in client.cookies.jar)
    client.headers["X-CSRF-Token"] = csrf
    result = client.post("/imports", json={"text": "customer: status?\nagent: checking"})
    key = result.raise_for_status().json()["id"]
    with httpx.Client(base_url=base, trust_env=False) as other:
        assert other.delete("/imports/" + key).status_code in (401, 403, 404)
    client.delete("/imports/" + key).raise_for_status()
    print("Private preview deleted")
