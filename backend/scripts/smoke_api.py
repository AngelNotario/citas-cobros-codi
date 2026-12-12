"""Prueba contra la API desplegada en AWS, firmando como lo hará el plugin de WordPress.

Variables de entorno:
    API_URL       p. ej. https://xxxx.execute-api.us-east-1.amazonaws.com/dev/
    TENANT_ID     p. ej. tn_demo
    SITE_SECRET   secreto del sitio (site_signing_secret en SSM)

Hace tres comprobaciones:
1. Petición sin firma → debe dar 401.
2. Aviso de pago falso en la URL de webhooks → debe dar 401.
3. Crear cobro QR de $0.01 firmado → 201 si la cuenta tiene CoDi; si no, 502 con el motivo de pey.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from citas_cobros.entrypoints import site_auth  # noqa: E402


def call(method: str, url: str, body: bytes | None, headers: dict) -> tuple[int, dict]:
    req = urllib.request.Request(url, data=body, method=method, headers=headers)  # noqa: S310
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        raw = exc.read() or b"{}"
        try:
            return exc.code, json.loads(raw)
        except json.JSONDecodeError:
            return exc.code, {"raw": raw[:200].decode(errors="replace")}


def main() -> int:
    api = os.environ["API_URL"].rstrip("/")
    tenant = os.environ["TENANT_ID"]
    secret = os.environ["SITE_SECRET"]
    stage_prefix = urlparse(api).path  # "/dev"

    status, _ = call("POST", f"{api}/v1/charges", b"{}", {"Content-Type": "application/json"})
    print(f"1) Sin firma: HTTP {status} (esperado 401)")

    status, _ = call(
        "POST",
        f"{api}/webhooks/pey/{tenant}",
        b'{"type":"x"}',
        {
            "webhook-id": "m",
            "webhook-timestamp": str(int(time.time())),
            "webhook-signature": "v1,AAAA",
        },
    )
    print(f"2) Webhook con firma falsa: HTTP {status} (esperado 401)")

    body = json.dumps(
        {
            "bookingRef": "smoke-" + uuid.uuid4().hex[:6],
            "amount": "0.01",
            "method": "QR",
            "concept": "Prueba API",
            "expiresInSeconds": 360,
        }
    ).encode()
    ts = int(time.time())
    request_id = uuid.uuid4().hex
    path = "/v1/charges"  # ruta sin la etapa, como la ve API Gateway
    headers = {
        "Content-Type": "application/json",
        "X-Citas-Tenant": tenant,
        "X-Citas-Request-Id": request_id,
        "X-Citas-Timestamp": str(ts),
        "X-Citas-Signature": site_auth.sign(secret, request_id, ts, "POST", path, body),
        "Idempotency-Key": request_id,
    }
    status, data = call("POST", f"{api}{path}", body, headers)
    print(f"3) Crear cobro firmado: HTTP {status}")
    print("   " + json.dumps(data, ensure_ascii=False)[:400])
    print(f"   (etapa detectada: {stage_prefix})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
