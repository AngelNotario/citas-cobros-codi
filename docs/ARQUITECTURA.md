# Arquitectura

Este documento explica cómo está organizado el sistema y por qué se eligió cada parte.

## Principios

1. **Serverless en AWS.** API Gateway, Lambda y DynamoDB. Así pey puede desplegarlo en su propia cuenta con `cdk deploy`, sin aprender un stack nuevo.
2. **Multi-negocio desde el inicio.** Cada sitio de WordPress es un *tenant* con sus propias credenciales.
3. **Lógica de negocio independiente de la tecnología.** El núcleo no sabe de AWS ni de WordPress. Otros canales (Shopify, otros CMS) solo cambian de adaptador.
4. **Cero custodia.** El dinero va de la cuenta del cliente a la del negocio por CoDi. El sistema solo lleva el registro del cobro.

## Motor de cobros (`backend/`)

```
backend/src/citas_cobros/
├── domain/          Entidades y reglas puras: Charge, Tenant, estados y transiciones.
├── application/     Casos de uso: CreateCharge, HandlePaymentWebhook, GetChargeStatus, CancelCharge.
│   └── ports/       Interfaces: PaymentProvider, ChargeRepository, TenantRepository, SecretStore, Clock.
├── adapters/        Implementaciones: cliente de pey, DynamoDB, SSM, SQS, proveedor simulado.
└── entrypoints/     Handlers de Lambda. Son delgados: traducen eventos y llaman casos de uso.
```

**Reglas:**

- `domain` no importa nada de `adapters` ni de `boto3`.
- Los casos de uso reciben sus puertos por inyección, así que se prueban sin AWS.

### Estados de un cobro

| Estado | Significado |
|---|---|
| `PENDING` | El mensaje de cobro existe y espera pago. |
| `PAID` | pey confirmó el pago con `status=PAID`. |
| `EXPIRED` | Venció el tiempo para pagar. Lo decide nuestro sistema, porque pey no envía evento de vencimiento. |
| `CANCELED` | Se canceló antes de pagar, o el proveedor rechazó la creación. |
| `NEEDS_REVIEW` | Llegó un pago que no corresponde (por ejemplo, un segundo pago). Requiere revisión manual. |

### Confirmación antes de marcar un pago

Un webhook no basta. Antes de marcar un cobro como pagado, el motor consulta `GET /transaction/{id}` y verifica que:

- el estado sea `PAID`;
- el mensaje de cobro coincida con el del cobro;
- `metadata.chargeId` coincida con el cobro.

Si pey todavía no tiene la transacción, responde 409 y pey reintenta el webhook.

## Base de datos (DynamoDB)

Una sola tabla con llave `PK` / `SK` (diseño *single-table*):

- tenants, cobros y eventos de webhook;
- ítems de idempotencia con escritura condicional;
- índices secundarios para buscar por `transactionId` y por negocio;
- atributo `ttl` para los eventos antiguos;
- bloqueo optimista con el campo `version`.

## Secretos

Cada negocio tiene un parámetro JSON en SSM Parameter Store (SecureString) en `/citas-cobros/{env}/tenants/{tenantId}/secrets`, con:

- `pey_api_key`
- `pey_webhook_secret`
- `site_signing_secret`

Se usa SSM y no Secrets Manager porque Secrets Manager cobra por secreto, y con muchos negocios el costo crece por cliente.

## Comunicación con WordPress

- **Del sitio al motor:** cada petición lleva `X-Citas-Tenant`, `X-Citas-Request-Id`, `X-Citas-Timestamp` y `X-Citas-Signature` (HMAC-SHA256). La firma cubre el método, la ruta, la marca de tiempo y el cuerpo.
- **Del motor al sitio:** los avisos se firman con Standard Webhooks y se reintentan desde una cola SQS con cola de fallidos (DLQ).
- **Respaldo:** si el aviso falla, el navegador consulta el estado al motor (nunca directamente a pey).

## Plugin de WordPress (`plugin/citas-anticipo/`)

| Capa | Contenido |
|---|---|
| `Domain/` | Reglas de agenda: disponibilidad, apartado, expiración y confirmación. |
| `Application/` | Casos de uso: reservar, confirmar desde el aviso, expirar apartados. |
| `Infrastructure/` | Repositorios con `$wpdb`, cliente HTTP (`wp_remote_*`) y WP-Cron. |
| `Http/` | Endpoints REST y shortcode de reserva. |
| `Admin/` | Pantallas de ajustes, servicios y citas. |
| `WooCommerce/` | Pasarela CoDi, pagos de pedidos y compatibilidad con HPOS y bloques. |

El plugin sigue las convenciones de WordPress.org: PHP 8.1+, textos traducibles y clases con namespace y autoload PSR-4.

## Infraestructura (`infra/`)

- Un stack por entorno, parametrizado, sin cuentas ni ARNs fijos.
- Recursos: API Gateway (REST), Lambdas, tabla DynamoDB con PITR, parámetros SSM, colas SQS con DLQ y alarmas de CloudWatch.
- IAM con mínimo privilegio por Lambda.
- Las pruebas de plantilla verifican los recursos sin desplegar nada.

## Observabilidad

- Logs JSON, una línea por evento, sin secretos ni números de celular.
- Alarmas de CloudWatch por errores de Lambda y por mensajes en la DLQ, enviadas a un tema SNS.
- Cada error de pey se registra con su `requestId`.
