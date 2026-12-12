"""Páginas HTML del conector (sin dependencias ni paso de compilación).

Las plantillas viven en templates/:
- admin.html: pantalla de ajustes que la tienda ve dentro de su panel de Shopify (App Bridge).
- pay.html:   página de pago del cliente (QR, solicitud al celular o link de pago).
- error.html: mensaje cuando el link no sirve.
Los marcadores __ASI__ se reemplazan aquí; los datos van escapados.
"""

from __future__ import annotations

import html
import json
from functools import cache
from pathlib import Path

_HERE = Path(__file__).parent
STATIC_FILES = {"qrcode.js": _HERE / "static" / "qrcode.js"}


@cache
def _template(name: str) -> str:
    return (_HERE / "templates" / name).read_text(encoding="utf-8")


def _render(name: str, **values: str) -> str:
    page = _template(name).replace("__CSS__", _template("base.css"))
    for key, value in values.items():
        page = page.replace(f"__{key}__", value)
    return page


def _json(data: object) -> str:
    # Evita cerrar la etiqueta <script> desde los datos.
    return json.dumps(data, ensure_ascii=False).replace("</", "<\\/")


def admin_page(client_id: str) -> str:
    return _render("admin.html", CLIENT_ID=html.escape(client_id))


def pay_page(token: str, state: dict) -> str:
    return _render("pay.html", TOKEN=_json(token), STATE=_json(state))


def error_page(message: str) -> str:
    return _render("error.html", MESSAGE=html.escape(message))


def static_file(name: str) -> bytes | None:
    path = STATIC_FILES.get(name)  # lista cerrada: nada de rutas arbitrarias
    return path.read_bytes() if path else None
