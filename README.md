# Citas con anticipo y cobros CoDi

Plugin de WordPress y WooCommerce que cobra un anticipo por **CoDi** (QR, solicitud a la app del banco o link de pago) con la API de **pey**. Si el cliente paga a tiempo, la cita o el pedido se confirma solo. Si no paga, el horario se libera.

Proyecto para la **Hackatón México 2026** (pey, AI Builders México).

## Qué incluye

| Carpeta | Qué es |
|---|---|
| `plugin/citas-anticipo/` | Plugin de WordPress (PHP 8.1+): reservas con anticipo y pasarela CoDi para WooCommerce. |
| `backend/` | Motor de cobros en Python 3.12 (arquitectura hexagonal): crea cobros con pey, recibe webhooks firmados y notifica al sitio. |
| `infra/` | Infraestructura como código con AWS CDK (Python): API Gateway, Lambda, DynamoDB, SQS, SSM y alarmas. |
| `shopify/` | Extensión de app de Shopify (en desarrollo). |
| `scripts/` | Utilidades para preparar un WordPress local de pruebas. |

## Uso de la API de pey

- `POST /codi/qr` y `POST /codi/pn` crean el mensaje de cobro CoDi (QR y solicitud al celular).
- `POST /payment-link/create` crea un link de pago.
- `GET /transaction/{id}` confirma que el pago está en `PAID` antes de marcar la cita o el pedido como pagado.
- Los webhooks `codi.qr.payment_received`, `codi.pn.payment_received` y `payment_link.status_updated` se verifican con la firma **Standard Webhooks** (`webhook-signature`) antes de procesarse.
- Cada webhook se procesa una sola vez (idempotencia con escritura condicional en DynamoDB).
- Los cobros guardan `chargeId` y `bookingRef` en `metadata`, y la clave de rastreo del pago se guarda para conciliar con el estado de cuenta.

## Instalación del plugin (WordPress)

1. Descarga `citas-anticipo` como ZIP desde la carpeta `plugin/` o compila el paquete.
2. En WordPress: **Plugins → Añadir → Subir plugin**, y activa **Citas con anticipo**.
3. Ve a **Citas → Ajustes**, pega la URL del motor de cobros, el secreto del sitio y el ID del negocio, y pulsa **Probar conexión**.
4. Crea servicios en **Citas → Servicios** y pon la página de reserva con el shortcode `[citas_anticipo]`.
5. Para WooCommerce: **WooCommerce → Ajustes → Pagos → CoDi (pey)**, activa la pasarela y elige las formas de pago.

Las tablas se crean al activar el plugin. `uninstall.php` borra los datos solo si el administrador lo elige.

## Despliegue del backend (AWS)

Requisitos: Python 3.12, Node.js (para la CLI de CDK), AWS CLI con credenciales de una cuenta propia.

```bash
# Motor de cobros: pruebas
cd backend
python -m venv .venv && .venv\Scripts\activate    # En Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"
pytest
ruff check .

# Infraestructura
cd ../infra
python -m venv .venv && .venv\Scripts\activate
pip install -r requirements.txt
cdk bootstrap                                     # Solo la primera vez en la cuenta
cdk deploy -c env=dev --outputs-file cdk-outputs-dev.json
```

Los secretos del negocio (API key de pey, secreto del webhook y secreto HMAC del sitio) se guardan en **SSM Parameter Store (SecureString)** en la ruta `/citas-cobros/{env}/tenants/{tenantId}/secrets`. Nunca van en el código ni en Git.

Cada API key de pey necesita su propio webhook registrado en el portal de pey, apuntando a `/webhooks/pey/{tenantId}`.

## Pruebas

- Backend: `pytest` y `ruff check` en `backend/`.
- Infraestructura: pruebas de plantilla en `infra/`.
- Plugin: `composer install` y `vendor/bin/phpunit` en `plugin/citas-anticipo/`.

## Documentación

- [CHANGELOG.md](CHANGELOG.md): historial de cambios.
- [DECLARACION_COMPONENTES.md](DECLARACION_COMPONENTES.md): componentes de terceros y trabajo previo.
- [docs/guion-video.md](docs/guion-video.md): guion del video demostrativo.

## Estado

- Versión del plugin: 0.2.0.
- Probado en producción con pagos reales de $0.01 por CoDi (QR y solicitud al celular) y pedidos de WooCommerce.

## Licencia

Pendiente de definir.
