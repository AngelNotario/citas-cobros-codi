"""Prueba real contra pey: crea un QR CoDi de $0.01 con el adaptador del proyecto.

No mueve dinero: solo genera el mensaje de cobro. Si nadie lo paga, vence solo.

Uso (PowerShell), leyendo la llave desde SSM sin mostrarla:
    $env:PEY_API_KEY = (aws ssm get-parameter --name /citas-cobros/dev/tenants/tn_demo/secrets `
        --with-decryption --query Parameter.Value --output text | ConvertFrom-Json).pey_api_key
    .venv\\Scripts\\python.exe scripts\\smoke_pey.py
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from citas_cobros.adapters.pey import PeyPaymentProvider  # noqa: E402
from citas_cobros.application.errors import PaymentProviderError  # noqa: E402
from citas_cobros.application.ports import ProviderChargeRequest  # noqa: E402
from citas_cobros.domain import Money  # noqa: E402


def main() -> int:
    api_key = os.environ.get("PEY_API_KEY", "")
    if not api_key:
        print("Falta la variable PEY_API_KEY.")
        return 2

    req = ProviderChargeRequest(
        amount=Money.of("0.01"),
        concept="Prueba citas-cobros",
        expires_in_seconds=360,
        metadata={"tenantId": "tn_demo", "chargeId": "smoke", "bookingRef": "smoke"},
    )
    try:
        result = PeyPaymentProvider().create_qr(api_key, req)
    except PaymentProviderError as exc:
        print(f"pey rechazó el QR: {exc} (reintentable={exc.retryable})")
        return 1

    print(f"QR creado. IDC={result.provider_charge_id}")
    print(f"qrString (inicio)={(result.qr_string or '')[:40]}...")

    # Consulta de respaldo: transacciones de ese QR (debe estar vacía porque nadie pagó).
    url = f"https://api.pey.mx/transaction/codi/qr/{result.provider_charge_id}"
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {api_key}"})  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=10) as resp:  # noqa: S310
            data = json.loads(resp.read())
            pagos = len(data.get("items", []))
            print(f"Consulta de transacciones: HTTP {resp.status}, {pagos} pagos")
    except urllib.error.HTTPError as exc:
        print(f"Consulta de transacciones: HTTP {exc.code} {exc.read()[:200]!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
