"""Infraestructura del conector de Shopify (AWS CDK, Python).

Stack aparte del motor: se despliega con `cdk deploy CitasShopify-<env>` sin tocar el
motor de cobros. Usa la misma tabla de DynamoDB (patrón de una sola tabla) y llama a
la API del motor como cualquier otro sitio, con su firma.

Datos que no viven en el código:
- /citas-cobros/{env}/shopify/app (SSM SecureString): {"client_id", "client_secret"} de la
  app de Shopify. Se guarda con backend/scripts/set_shopify_app.ps1.
- URL del motor: contexto `engineApiUrl` o, si no se da, la salida ApiUrl del motor en
  cdk-outputs-<env>.json.
"""

from __future__ import annotations

from pathlib import Path

from aws_cdk import CfnOutput, Duration, RemovalPolicy, Stack, Tags
from aws_cdk import aws_apigateway as apigw
from aws_cdk import aws_cloudwatch as cw
from aws_cdk import aws_dynamodb as ddb
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from constructs import Construct

BACKEND_SRC = Path(__file__).resolve().parents[2] / "backend" / "src"


class ShopifyStack(Stack):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        env_name: str,
        engine_api_url: str,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        if not engine_api_url.startswith("https://"):
            raise ValueError("engineApiUrl debe ser la URL https de la API del motor.")
        prefix = f"citas-cobros-{env_name}"
        Tags.of(self).add("Project", "citas-cobros")
        Tags.of(self).add("Component", "shopify")
        Tags.of(self).add("Environment", env_name)

        table = ddb.Table.from_table_name(self, "EngineTable", prefix)

        param = f"arn:{self.partition}:ssm:{self.region}:{self.account}:parameter"
        shopify_root = f"/citas-cobros/{env_name}/shopify"
        tenants_root = f"/citas-cobros/{env_name}/tenants"

        fn = lambda_.Function(
            self,
            "ShopifyFn",
            function_name=f"{prefix}-shopify",
            runtime=lambda_.Runtime.PYTHON_3_12,
            architecture=lambda_.Architecture.ARM_64,
            handler="citas_shopify.handler.handler",
            code=lambda_.Code.from_asset(
                str(BACKEND_SRC), exclude=["**/__pycache__", "**/*.pyc"]
            ),
            memory_size=256,
            timeout=Duration.seconds(20),
            environment={
                "TABLE_NAME": prefix,
                "ENV_NAME": env_name,
                "SECRETS_PATH_TEMPLATE": tenants_root + "/{tenant_id}/secrets",
                "ENGINE_API_URL": engine_api_url,
                "LOG_LEVEL": "INFO",
            },
            log_group=logs.LogGroup(
                self,
                "ShopifyLogs",
                log_group_name=f"/aws/lambda/{prefix}-shopify",
                retention=logs.RetentionDays.ONE_MONTH,
                removal_policy=RemovalPolicy.DESTROY,
            ),
        )
        table.grant_read_write_data(fn)
        # Mínimo privilegio: lee la app y los tokens de tiendas; escribe solo los negocios
        # de Shopify (shp_*), nunca los de otros sitios.
        fn.add_to_role_policy(
            iam.PolicyStatement(
                actions=["ssm:GetParameter"],
                resources=[f"{param}{shopify_root}/*", f"{param}{tenants_root}/shp_*"],
            )
        )
        fn.add_to_role_policy(
            iam.PolicyStatement(
                actions=["ssm:PutParameter", "ssm:DeleteParameter"],
                resources=[f"{param}{shopify_root}/shops/*", f"{param}{tenants_root}/shp_*"],
            )
        )

        api = apigw.RestApi(
            self,
            "ShopifyApi",
            rest_api_name=f"{prefix}-shopify",
            description="Conector de Shopify para cobros CoDi (pey)",
            deploy_options=apigw.StageOptions(
                stage_name=env_name,
                throttling_rate_limit=20,
                throttling_burst_limit=40,
                metrics_enabled=True,
            ),
            endpoint_types=[apigw.EndpointType.REGIONAL],
        )
        integration = apigw.LambdaIntegration(fn)
        root = api.root.add_resource("shopify")
        root.add_resource("app").add_method("GET", integration)
        api_res = root.add_resource("api")
        settings = api_res.add_resource("settings")
        settings.add_method("GET", integration)
        settings.add_method("POST", integration)
        api_res.add_resource("orders").add_resource("{orderId}").add_resource(
            "simulate"
        ).add_method("POST", integration)
        root.add_resource("webhooks").add_method("POST", integration)
        pay = root.add_resource("pay")
        pay.add_resource("start").add_method("GET", integration)
        token = pay.add_resource("{token}")
        token.add_method("GET", integration)
        token.add_resource("state").add_method("GET", integration)
        token.add_resource("charge").add_method("POST", integration)
        root.add_resource("static").add_resource("{name}").add_method("GET", integration)
        root.add_resource("engine-callback").add_resource("{tenantId}").add_method(
            "POST", integration
        )

        cw.Alarm(
            self,
            "ShopifyErrors",
            alarm_name=f"{prefix}-shopify-errores",
            metric=fn.metric_errors(period=Duration.minutes(5)),
            threshold=1,
            evaluation_periods=1,
            comparison_operator=cw.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
            treat_missing_data=cw.TreatMissingData.NOT_BREACHING,
        )

        CfnOutput(self, "ShopifyApiUrl", value=api.url)
        CfnOutput(self, "AppUrl", value=f"{api.url}shopify/app")
        CfnOutput(self, "WebhooksUrl", value=f"{api.url}shopify/webhooks")
        CfnOutput(self, "PayStartUrl", value=f"{api.url}shopify/pay/start")
