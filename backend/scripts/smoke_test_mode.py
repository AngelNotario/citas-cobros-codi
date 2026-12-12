"""Prueba en vivo del modo prueba contra la API desplegada (no mueve dinero).

Variables de entorno: API_URL, TENANT_ID, SITE_SECRET (igual que smoke_api.py).
1. Crea un cobro QR en modo prueba.
2. Simula el pago → PAID.
3. Simula un segundo pago → NEEDS_REVIEW con el pago extra registrado.
4. Intenta simular sobre un cobro real → debe rechazarse (409).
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

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from citas_cobros.entrypoints import site_auth  # noqa: E402

API = os.environ["API_URL"].rstrip("/")
TENANT = os.environ["TENANT_ID"]
SECRET = os.environ["SITE_SECRET"]


def signed(method: str, path: str, payload: dict | None, idem: str | None = None):
    body = json.dumps(payload).encode() if payload is not None else b""
    ts, rid = int(time.time()), uuid.uuid4().hex
    headers = {
        "Content-Type": "application/json",
        "X-Citas-Tenant": TENANT,
        "X-Citas-Request-Id": rid,
        "X-Citas-Timestamp": str(ts),
        "X-Citas-Signature": site_auth.sign(SECRET, rid, ts, method, path, body),
    }
    if idem:
        headers["Idempotency-Key"] = idem
    req = urllib.request.Request(API + path, data=body or None, method=method, headers=headers)  # noqa: S310
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


def main() -> int:
    ref = "smoke-test-" + uuid.uuid4().hex[:6]
    status, charge = signed(
        "POST",
        "/v1/charges",
        {
            "bookingRef": ref,
            "amount": "150",
            "method": "QR",
            "concept": "Prueba modo test",
            "expiresInSeconds": 600,
            "mode": "test",
        },
        idem=ref,
    )
    print(
        f"1) Cobro de prueba: HTTP {status}, livemode={charge.get('livemode')}, "
        f"estado={charge.get('status')}"
    )
    cid = charge["id"]

    status, paid = signed("POST", f"/v1/charges/{cid}/simulate", {})
    print(
        f"2) Simular pago: HTTP {status}, estado={paid.get('status')}, "
        f"rastreo={paid.get('tracking_key')}"
    )

    status, doble = signed("POST", f"/v1/charges/{cid}/simulate", {})
    print(
        f"3) Simular pago doble: HTTP {status}, estado={doble.get('status')}, "
        f"total={doble.get('total_received')}, extras={len(doble.get('extra_payments', []))}"
    )
    print(f"   motivo: {doble.get('review_reason')}")

    real_ref = "smoke-real-" + uuid.uuid4().hex[:6]
    status, real = signed(
        "POST",
        "/v1/charges",
        {
            "bookingRef": real_ref,
            "amount": "0.01",
            "method": "QR",
            "concept": "Prueba real",
            "expiresInSeconds": 360,
        },
        idem=real_ref,
    )
    print(f"4) Cobro real: HTTP {status}, livemode={real.get('livemode')}")
    status, err = signed("POST", f"/v1/charges/{real['id']}/simulate", {})
    print(
        f"   Simular sobre cobro real: HTTP {status} {err.get('error', {}).get('type')} "
        "(esperado 409 NOT_IN_TEST_MODE)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
