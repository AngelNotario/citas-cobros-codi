"""Plantilla del conector de Shopify."""

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Match, Template
from stacks.shopify_stack import ShopifyStack

ENGINE = "https://abc123.execute-api.us-east-1.amazonaws.com/dev/"


def template() -> Template:
    app = cdk.App()
    stack = ShopifyStack(
        app,
        "S",
        env_name="dev",
        engine_api_url=ENGINE,
        env=cdk.Environment(account="111111111111", region="us-east-1"),
    )
    return Template.from_stack(stack)


def test_no_crea_otra_tabla_y_usa_la_del_motor():
    t = template()
    t.resource_count_is("AWS::DynamoDB::Table", 0)
    t.has_resource_properties(
        "AWS::Lambda::Function",
        {
            "Runtime": "python3.12",
            "Handler": "citas_shopify.handler.handler",
            "Architectures": ["arm64"],
            "Environment": {
                "Variables": Match.object_like(
                    {"TABLE_NAME": "citas-cobros-dev", "ENGINE_API_URL": ENGINE}
                )
            },
        },
    )


def test_permisos_de_ssm_limitados_a_shopify_y_negocios_shp():
    t = template()
    policies = t.find_resources("AWS::IAM::Policy")
    text = str(policies)
    assert "parameter/citas-cobros/dev/shopify/*" in text
    assert "parameter/citas-cobros/dev/tenants/shp_*" in text
    # Nunca permiso de escritura sobre todos los negocios.
    assert "parameter/citas-cobros/dev/tenants/*" not in text


def test_rutas_de_la_api():
    t = template()
    paths = {
        r["Properties"]["PathPart"]
        for r in t.find_resources("AWS::ApiGateway::Resource").values()
    }
    for part in ["shopify", "app", "settings", "simulate", "webhooks", "pay", "start",
                 "{token}", "state", "charge", "static", "engine-callback", "{tenantId}"]:
        assert part in paths
    t.resource_count_is("AWS::ApiGateway::Method", 11)


def test_rechaza_url_del_motor_sin_https():
    with pytest.raises(ValueError):
        ShopifyStack(cdk.App(), "X", env_name="dev", engine_api_url="http://x")
