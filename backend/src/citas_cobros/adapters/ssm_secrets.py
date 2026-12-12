"""Lectura de secretos por negocio desde SSM Parameter Store (SecureString).

Ruta: /citas-cobros/{env}/tenants/{tenantId}/secrets → JSON con
pey_api_key, pey_webhook_secret, site_signing_secret.

Se guarda en memoria unos minutos para no consultar SSM en cada petición
(las Lambdas reutilizan el proceso entre invocaciones).
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from typing import Any

from citas_cobros.application.ports import TenantSecrets

_TENANT_ID_RE = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")
REQUIRED_KEYS = ("pey_api_key", "pey_webhook_secret", "site_signing_secret")


class SecretsNotConfigured(RuntimeError):
    pass


class SsmSecretStore:
    def __init__(
        self,
        client: Any,
        *,
        path_template: str,
        cache_seconds: float = 300.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if "{tenant_id}" not in path_template:
            raise ValueError("path_template debe contener {tenant_id}.")
        self._client = client
        self._template = path_template
        self._ttl = cache_seconds
        self._clock = clock
        self._cache: dict[str, tuple[float, TenantSecrets]] = {}

    def tenant_secrets(self, tenant_id: str) -> TenantSecrets:
        if not _TENANT_ID_RE.fullmatch(tenant_id or ""):
            # Evita que un id manipulado lea otra ruta de SSM.
            raise SecretsNotConfigured("Identificador de negocio inválido.")
        cached = self._cache.get(tenant_id)
        now = self._clock()
        if cached and now - cached[0] < self._ttl:
            return cached[1]

        name = self._template.format(tenant_id=tenant_id)
        try:
            response = self._client.get_parameter(Name=name, WithDecryption=True)
        except self._client.exceptions.ParameterNotFound as exc:
            raise SecretsNotConfigured(f"No hay secretos para el negocio {tenant_id}.") from exc

        try:
            data = json.loads(response["Parameter"]["Value"])
        except (KeyError, json.JSONDecodeError) as exc:
            raise SecretsNotConfigured("El parámetro de secretos no es JSON válido.") from exc
        missing = [k for k in REQUIRED_KEYS if not data.get(k)]
        if missing:
            raise SecretsNotConfigured(f"Faltan secretos: {', '.join(missing)}.")

        secrets = TenantSecrets(**{k: str(data[k]) for k in REQUIRED_KEYS})
        self._cache[tenant_id] = (now, secrets)
        return secrets

    def invalidate(self, tenant_id: str) -> None:
        self._cache.pop(tenant_id, None)
