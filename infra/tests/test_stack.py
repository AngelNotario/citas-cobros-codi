"""Verifica la plantilla que genera CDK antes de desplegar."""

import aws_cdk as cdk
from aws_cdk.assertions import Match, Template
from stacks.cobros_stack import CobrosStack


def template(env_name="dev") -> Template:
    app = cdk.App()
    stack = CobrosStack(
        app, "T", env_name=env_name, env=cdk.Environment(account="111111111111", region="us-east-1")
    )
    return Template.from_stack(stack)


def test_tabla_una_sola_con_ttl_y_pago_por_uso():
    t = template()
    t.resource_count_is("AWS::DynamoDB::Table", 1)
    t.has_resource_properties(
        "AWS::DynamoDB::Table",
        {
            "BillingMode": "PAY_PER_REQUEST",
            "TimeToLiveSpecification": {"AttributeName": "ttl", "Enabled": True},
            "KeySchema": [
                {"AttributeName": "PK", "KeyType": "HASH"},
                {"AttributeName": "SK", "KeyType": "RANGE"},
            ],
        },
    )


def test_lambdas_python_312_arm():
    t = template()
    t.resource_count_is("AWS::Lambda::Function", 3)
    t.all_resources_properties(
        "AWS::Lambda::Function",
        {
            "Runtime": "python3.12",
            "Architectures": ["arm64"],
        },
    )


def test_cola_con_dlq_y_respuesta_parcial():
    t = template()
    t.has_resource_properties(
        "AWS::SQS::Queue",
        {
            "RedrivePolicy": Match.object_like({"maxReceiveCount": 5}),
        },
    )
    t.has_resource_properties(
        "AWS::Lambda::EventSourceMapping",
        {
            "FunctionResponseTypes": ["ReportBatchItemFailures"],
        },
    )


def test_permiso_ssm_solo_a_la_ruta_del_entorno():
    t = template()
    policies = t.find_resources("AWS::IAM::Policy")
    text = str(policies)
    assert "/citas-cobros/dev/tenants/*" in text
    assert "ssm:GetParameter" in text
    assert "ssm:*" not in text


def test_rutas_de_la_api():
    t = template()
    t.has_resource_properties("AWS::ApiGateway::Resource", {"PathPart": "{chargeId}"})
    t.has_resource_properties("AWS::ApiGateway::Resource", {"PathPart": "{tenantId}"})
    t.resource_count_is("AWS::ApiGateway::Method", 5)


def test_prod_retiene_datos_y_activa_pitr():
    t = template("prod")
    t.has_resource("AWS::DynamoDB::Table", {"DeletionPolicy": "Retain"})
    t.has_resource_properties(
        "AWS::DynamoDB::Table",
        {
            "PointInTimeRecoverySpecification": {"PointInTimeRecoveryEnabled": True},
        },
    )
