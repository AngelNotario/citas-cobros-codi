"""Infraestructura del motor de cobros (AWS CDK, Python).

Todo se despliega con `cdk deploy -c env=<dev|prod>` en la cuenta de quien lo opere
(nada de ARNs ni cuentas fijas), para que pey pueda instalarlo en su propia cuenta.
"""

from __future__ import annotations

from pathlib import Path

from aws_cdk import CfnOutput, Duration, RemovalPolicy, Stack, Tags
from aws_cdk import aws_apigateway as apigw
from aws_cdk import aws_cloudwatch as cw
from aws_cdk import aws_cloudwatch_actions as cw_actions
from aws_cdk import aws_dynamodb as ddb
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_lambda_event_sources as sources
from aws_cdk import aws_logs as logs
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sns_subscriptions as subs
from aws_cdk import aws_sqs as sqs
from constructs import Construct

BACKEND_SRC = Path(__file__).resolve().parents[2] / "backend" / "src"


class CobrosStack(Stack):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        env_name: str,
        alert_email: str | None = None,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        is_prod = env_name == "prod"
        prefix = f"citas-cobros-{env_name}"
        Tags.of(self).add("Project", "citas-cobros")
        Tags.of(self).add("Environment", env_name)

        # ── Datos ───────────────────────────────────────────────────────────
        table = ddb.Table(
            self,
            "Table",
            table_name=prefix,
            partition_key=ddb.Attribute(name="PK", type=ddb.AttributeType.STRING),
            sort_key=ddb.Attribute(name="SK", type=ddb.AttributeType.STRING),
            billing_mode=ddb.BillingMode.PAY_PER_REQUEST,
            time_to_live_attribute="ttl",
            point_in_time_recovery_specification=ddb.PointInTimeRecoverySpecification(
                point_in_time_recovery_enabled=is_prod
            ),
            removal_policy=RemovalPolicy.RETAIN if is_prod else RemovalPolicy.DESTROY,
        )

        # ── Cola de avisos al sitio ─────────────────────────────────────────
        dlq = sqs.Queue(
            self,
            "NotifyDlq",
            queue_name=f"{prefix}-notify-dlq",
            retention_period=Duration.days(14),
            encryption=sqs.QueueEncryption.SQS_MANAGED,
            enforce_ssl=True,
        )
        notifier_timeout = Duration.seconds(30)
        queue = sqs.Queue(
            self,
            "NotifyQueue",
            queue_name=f"{prefix}-notify",
            visibility_timeout=Duration.seconds(notifier_timeout.to_seconds() * 6),
            encryption=sqs.QueueEncryption.SQS_MANAGED,
            enforce_ssl=True,
            dead_letter_queue=sqs.DeadLetterQueue(max_receive_count=5, queue=dlq),
        )

        # ── Funciones ───────────────────────────────────────────────────────
        secrets_path = f"/citas-cobros/{env_name}/tenants"
        common_env = {
            "TABLE_NAME": table.table_name,
            "NOTIFY_QUEUE_URL": queue.queue_url,
            "SECRETS_PATH_TEMPLATE": secrets_path + "/{tenant_id}/secrets",
            "PEY_BASE_URL": "https://api.pey.mx",
            "LOG_LEVEL": "INFO",
        }
        code = lambda_.Code.from_asset(str(BACKEND_SRC), exclude=["**/__pycache__", "**/*.pyc"])
        ssm_read = iam.PolicyStatement(
            actions=["ssm:GetParameter"],
            resources=[
                f"arn:{self.partition}:ssm:{self.region}:{self.account}:parameter{secrets_path}/*"
            ],
        )

        def function(name: str, handler: str, timeout: Duration) -> lambda_.Function:
            fn = lambda_.Function(
                self,
                f"{name}Fn",
                function_name=f"{prefix}-{name.lower()}",
                runtime=lambda_.Runtime.PYTHON_3_12,
                architecture=lambda_.Architecture.ARM_64,
                handler=handler,
                code=code,
                memory_size=256,
                timeout=timeout,
                environment=common_env,
                log_group=logs.LogGroup(
                    self,
                    f"{name}Logs",
                    log_group_name=f"/aws/lambda/{prefix}-{name.lower()}",
                    retention=logs.RetentionDays.ONE_MONTH,
                    removal_policy=RemovalPolicy.DESTROY,
                ),
            )
            fn.add_to_role_policy(ssm_read)
            return fn

        api_fn = function(
            "Api", "citas_cobros.entrypoints.api_handler.handler", Duration.seconds(20)
        )
        webhook_fn = function(
            "Webhook", "citas_cobros.entrypoints.webhook_handler.handler", Duration.seconds(20)
        )
        notifier_fn = function(
            "Notifier", "citas_cobros.entrypoints.notifier_handler.handler", notifier_timeout
        )

        for fn in (api_fn, webhook_fn):
            table.grant_read_write_data(fn)
            queue.grant_send_messages(fn)
        notifier_fn.add_event_source(
            sources.SqsEventSource(queue, batch_size=10, report_batch_item_failures=True)
        )

        # ── API pública ─────────────────────────────────────────────────────
        api = apigw.RestApi(
            self,
            "Api",
            rest_api_name=prefix,
            description="Motor de cobros CoDi (pey) para citas con anticipo",
            deploy_options=apigw.StageOptions(
                stage_name=env_name,
                throttling_rate_limit=20,
                throttling_burst_limit=40,
                metrics_enabled=True,
            ),
            endpoint_types=[apigw.EndpointType.REGIONAL],
        )
        api_integration = apigw.LambdaIntegration(api_fn)
        v1 = api.root.add_resource("v1")
        charges = v1.add_resource("charges")
        charges.add_method("POST", api_integration)
        one = charges.add_resource("{chargeId}")
        one.add_method("GET", api_integration)
        one.add_resource("cancel").add_method("POST", api_integration)
        one.add_resource("simulate").add_method("POST", api_integration)

        webhooks = api.root.add_resource("webhooks").add_resource("pey")
        webhooks.add_resource("{tenantId}").add_method("POST", apigw.LambdaIntegration(webhook_fn))

        # ── Alarmas ─────────────────────────────────────────────────────────
        topic = sns.Topic(self, "Alerts", topic_name=f"{prefix}-alerts")
        if alert_email:
            topic.add_subscription(subs.EmailSubscription(alert_email))
        alarms = [
            cw.Alarm(
                self,
                "DlqNotEmpty",
                alarm_name=f"{prefix}-avisos-fallidos",
                alarm_description="Hay avisos que no se pudieron entregar a un sitio.",
                metric=dlq.metric_approximate_number_of_messages_visible(
                    period=Duration.minutes(5)
                ),
                threshold=1,
                evaluation_periods=1,
                comparison_operator=cw.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
                treat_missing_data=cw.TreatMissingData.NOT_BREACHING,
            )
        ]
        for name, fn in (("api", api_fn), ("webhook", webhook_fn)):
            alarms.append(
                cw.Alarm(
                    self,
                    f"{name}Errors",
                    alarm_name=f"{prefix}-{name}-errores",
                    metric=fn.metric_errors(period=Duration.minutes(5)),
                    threshold=1,
                    evaluation_periods=1,
                    comparison_operator=cw.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
                    treat_missing_data=cw.TreatMissingData.NOT_BREACHING,
                )
            )
        for alarm in alarms:
            alarm.add_alarm_action(cw_actions.SnsAction(topic))

        # ── Salidas ─────────────────────────────────────────────────────────
        CfnOutput(self, "ApiUrl", value=api.url)
        CfnOutput(self, "WebhookUrlTemplate", value=f"{api.url}webhooks/pey/{{tenantId}}")
        CfnOutput(self, "TableName", value=table.table_name)
        CfnOutput(self, "NotifyQueueUrl", value=queue.queue_url)
        CfnOutput(self, "SecretsPath", value=secrets_path + "/{tenantId}/secrets")
