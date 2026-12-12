#!/usr/bin/env python3
"""Punto de entrada de CDK.

cdk deploy -c env=dev                         # entorno de desarrollo
cdk deploy -c env=prod -c alertEmail=ops@x.mx # producción con alertas por correo
cdk deploy CitasShopify-dev -c env=dev        # solo el conector de Shopify
"""

import json
import os
from pathlib import Path

import aws_cdk as cdk
from stacks.cobros_stack import CobrosStack
from stacks.shopify_stack import ShopifyStack

app = cdk.App()
env_name = app.node.try_get_context("env") or "dev"
if env_name not in {"dev", "prod"}:
    raise ValueError("El contexto env debe ser 'dev' o 'prod'.")

aws_env = cdk.Environment(
    account=os.environ.get("CDK_DEFAULT_ACCOUNT"),
    region=os.environ.get("CDK_DEFAULT_REGION"),
)

CobrosStack(
    app,
    f"CitasCobros-{env_name}",
    env_name=env_name,
    alert_email=app.node.try_get_context("alertEmail"),
    env=aws_env,
    description="Motor de cobros CoDi para citas con anticipo (Hackatón México 2026)",
)


def engine_api_url() -> str | None:
    """URL del motor: contexto engineApiUrl o la salida del último despliegue del motor."""
    url = app.node.try_get_context("engineApiUrl")
    outputs = Path(__file__).parent / f"cdk-outputs-{env_name}.json"
    if not url and outputs.exists():
        url = json.loads(outputs.read_text()).get(f"CitasCobros-{env_name}", {}).get("ApiUrl")
    return url


# El conector solo se sintetiza si se conoce la URL del motor (primero se despliega el motor).
if engine_url := engine_api_url():
    ShopifyStack(
        app,
        f"CitasShopify-{env_name}",
        env_name=env_name,
        engine_api_url=engine_url,
        env=aws_env,
        description="Conector de Shopify para cobros CoDi (Hackatón México 2026)",
    )
app.synth()
