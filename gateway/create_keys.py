"""Cria as chaves virtuais de demonstração de governança do gateway.

Idempotente: recria as chaves com os aliases fixos a cada execução. Roda
dentro da rede do compose (serviço `gateway-init`, ou manualmente via
`docker compose exec gateway python /gateway/create_keys.py`), onde
`gateway` resolve para o container do gateway e `GATEWAY_KEY` vem do
ambiente — este script nunca imprime a master key, só as chaves criadas.

Duas chaves, uma por regra de governança:

- `demo-budget`      — orçamento (max_budget) menor que o custo de uma
                       chamada: a primeira passa, a seguinte é recusada.
- `demo-rate-limit`  — limite de requisições (rpm_limit = 1): a segunda
                       chamada no mesmo minuto é recusada.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

GATEWAY = os.environ.get("GATEWAY_URL", "http://gateway:4000")
MASTER_KEY = os.environ.get("GATEWAY_KEY", "")

KEYS = {
    "demo-budget": {
        "key_alias": "demo-budget",
        "max_budget": 0.000001,
        "budget_duration": "30d",
        "models": ["classification"],
    },
    "demo-rate-limit": {
        "key_alias": "demo-rate-limit",
        "rpm_limit": 1,
        "models": ["classification"],
    },
}


def _request(path, payload=None, method=None):
    headers = {
        "Authorization": f"Bearer {MASTER_KEY}",
        "Content-Type": "application/json",
    }
    data = json.dumps(payload).encode() if payload is not None else None
    if method is None:
        method = "POST" if data is not None else "GET"
    req = urllib.request.Request(
        GATEWAY + path, data=data, headers=headers, method=method
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        body = resp.read().decode()
    return json.loads(body) if body else {}


def wait_healthy():
    for _ in range(120):
        try:
            urllib.request.urlopen(GATEWAY + "/health/liveliness", timeout=2)
            return
        except Exception:
            time.sleep(1)
    print("gateway nao ficou saudavel", file=sys.stderr)
    sys.exit(1)


def delete_existing():
    """Remove chaves antigas com os mesmos aliases (torna a execucao idempotente)."""
    try:
        _request("/key/delete", {"key_aliases": list(KEYS.keys())})
    except urllib.error.HTTPError as exc:
        print(f"nao consegui apagar chaves antigas: {exc}", file=sys.stderr)


def main():
    wait_healthy()
    delete_existing()
    for alias, payload in KEYS.items():
        resp = _request("/key/generate", payload)
        key = resp.get("key") or resp.get("token")
        if not key:
            print(f"falha ao criar {alias}: {resp}", file=sys.stderr)
            sys.exit(1)
        print(f"{alias}={key}")


if __name__ == "__main__":
    main()
