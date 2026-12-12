# Citas con anticipo y cobros CoDi

**Cobra anticipos y pedidos por CoDi, sin comisiones, desde WordPress, WooCommerce o tu propio sistema.**
El cliente paga con su app bancaria, y la cita o el pedido se confirma solo cuando el dinero llega.

<p align="center">
  <a href="LICENSE"><img alt="Licencia MIT" src="https://img.shields.io/badge/licencia-MIT-7c5cff"></a>
  <img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-3776ab?logo=python&logoColor=white">
  <img alt="PHP 8.1+" src="https://img.shields.io/badge/PHP-8.1%2B-777bb4?logo=php&logoColor=white">
  <img alt="WordPress" src="https://img.shields.io/badge/WordPress-plugin-21759b?logo=wordpress&logoColor=white">
  <img alt="AWS CDK" src="https://img.shields.io/badge/AWS-CDK%20%2B%20Lambda-ff9900?logo=amazonaws&logoColor=white">
  <img alt="CoDi" src="https://img.shields.io/badge/pago-CoDi%20(pey)-0f766e">
</p>

<p align="center">
  <a href="#-qué-hace">Qué hace</a> ·
  <a href="#-arquitectura">Arquitectura</a> ·
  <a href="#-instalación-del-plugin">Instalación</a> ·
  <a href="#-despliegue-del-motor-en-aws">Despliegue</a> ·
  <a href="#-pruebas">Pruebas</a> ·
  <a href="#-contribuir">Contribuir</a>
</p>

---

Un negocio de servicios (consultorio, barbería, taller, despacho) o una tienda en línea instala el plugin en
WordPress. El cliente elige servicio y horario, y recibe un cobro CoDi: un QR, una solicitud que llega a su
app bancaria o un link de pago. Si paga a tiempo, la cita se confirma sola. Si no paga, el horario se libera para
otra persona.

Todo el dinero va directo de la cuenta del cliente a la cuenta del negocio. **El sistema nunca guarda fondos.**

## ✨ Qué hace

| | Función | Qué obtienes |
|---|---|---|
| 📅 | **Citas con anticipo** | Horario apartado mientras el cliente paga. Si no paga, el apartado vence y el horario se libera. |
| 🛒 | **Pasarela para WooCommerce** | Pago con CoDi en el checkout: QR, solicitud al celular o link de pago. |
| ⚡ | **Confirmación automática** | Un webhook firmado de pey avisa del pago y el sistema confirma la cita o el pedido. |
| 🧾 | **Conciliación** | Cada pago guarda su clave de rastreo y su estado para cotejarlo con el estado de cuenta. |
| 🧪 | **Modo prueba** | Un proveedor simulado permite probar todo el flujo sin llamar a pey ni cobrar dinero. |
| 🏢 | **Multi-negocio** | Un solo motor atiende a muchos sitios, cada uno con sus propias credenciales. |
| 🔐 | **Seguro por diseño** | Firmas de webhooks, idempotencia y secretos en SSM Parameter Store, nunca en el código. |

## 🏗️ Arquitectura

```
[Cliente en el navegador]
        │  reserva
        ▼
[WordPress + plugin]  ── agenda, horarios y citas (MySQL de WordPress)
        │  1. pide crear cobro (HTTPS, firma HMAC del negocio)
        ▼
[API Gateway → Lambda (Python)]  ── motor de cobros multi-tenant
        │  2. llama a la API de pey (QR, push o link)
        │  3. guarda el cobro en DynamoDB
        ▼
[pey / CoDi]
        │  4. webhook "pago recibido" (Standard Webhooks, firmado)
        ▼
[Lambda de webhooks]  ── verifica firma e idempotencia, confirma en pey, actualiza DynamoDB
        │  5. evento en SQS → aviso firmado al sitio (con reintentos)
        ▼
[WordPress]  ── confirma la cita o el pedido
```

- WordPress **nunca** llama a pey directamente. Todo cobro pasa por el motor.
- El motor usa arquitectura hexagonal (`domain/`, `application/`, `adapters/`, `entrypoints/`), así que la lógica de negocio no depende de AWS ni de WordPress.
- La infraestructura se define con AWS CDK en Python. Un stack por entorno (`dev`, `prod`).

Más detalle en [docs/ARQUITECTURA.md](docs/ARQUITECTURA.md).

## 🧩 Estructura

| Carpeta | Qué es |
|---|---|
| `backend/` | Motor de cobros en Python 3.12: dominio, casos de uso, adaptadores de pey y AWS, y handlers de Lambda. |
| `infra/` | Infraestructura como código con AWS CDK (API Gateway, Lambda, DynamoDB, SQS, SSM, alarmas). |
| `plugin/citas-anticipo/` | Plugin de WordPress (PHP 8.1+): reservas con anticipo y pasarela CoDi para WooCommerce. |
| `shopify/` | App de Shopify (en desarrollo). |
| `scripts/` | Utilidades para preparar un WordPress local de desarrollo. |
| `docs/` | Documentación de arquitectura y guiones. |

## 🔌 Uso de la API de pey

- `POST /codi/qr` y `POST /codi/pn` crean el mensaje de cobro CoDi (QR y solicitud al celular).
- `POST /payment-link/create` crea un link de pago.
- `GET /transaction/{id}` confirma que el pago está en `PAID` antes de marcar un cobro como pagado.
- Los webhooks `codi.qr.payment_received`, `codi.pn.payment_received` y `payment_link.status_updated` se verifican con la firma **Standard Webhooks** (`webhook-signature`) antes de procesarse.
- Cada webhook se procesa una sola vez gracias a una escritura condicional en DynamoDB.

## 🚀 Instalación del plugin

1. Sube `citas-anticipo` desde **Plugins → Añadir → Subir plugin** y actívalo.
2. Ve a **Citas → Ajustes**, pega la URL del motor, el secreto del sitio y el ID del negocio, y pulsa **Probar conexión**.
3. Crea servicios en **Citas → Servicios**.
4. Pon la página de reserva con el shortcode `[citas_anticipo]`.
5. Para WooCommerce: **WooCommerce → Ajustes → Pagos → CoDi (pey)**, activa la pasarela y elige las formas de pago.

Las tablas se crean al activar el plugin. `uninstall.php` borra los datos solo si el administrador lo elige.

## ☁️ Despliegue del motor en AWS

Requisitos: Python 3.12, Node.js (para la CLI de CDK) y AWS CLI con credenciales de tu propia cuenta.

```bash
cd infra
python -m venv .venv && .venv\Scripts\activate      # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
cdk bootstrap                                        # Solo la primera vez en la cuenta
cdk deploy -c env=dev --outputs-file cdk-outputs-dev.json
```

Los secretos de cada negocio (llave de pey, secreto del webhook y secreto HMAC del sitio) se guardan en
**SSM Parameter Store (SecureString)**, en la ruta `/citas-cobros/{env}/tenants/{tenantId}/secrets`.

Cada llave de pey necesita su propio webhook registrado en el portal de pey, apuntando a
`/webhooks/pey/{tenantId}`.

## 🧪 Pruebas

```bash
cd backend && pytest && ruff check .          # motor de cobros
cd infra && pytest                            # plantillas de CDK
cd plugin/citas-anticipo && vendor/bin/phpunit # plugin de WordPress
```

El flujo completo se prueba con `"mode": "test"` en `POST /v1/charges`, que usa el proveedor simulado.

## 📄 Documentación del proyecto

- [CHANGELOG.md](CHANGELOG.md): historial de cambios.
- [docs/ARQUITECTURA.md](docs/ARQUITECTURA.md): decisiones de diseño.
- [DECLARACION_COMPONENTES.md](DECLARACION_COMPONENTES.md): componentes de terceros y trabajo previo.
- [docs/guion-video.md](docs/guion-video.md): guion del video demostrativo.

## 🤝 Contribuir

Lee [CONTRIBUTING.md](CONTRIBUTING.md) para preparar el entorno y enviar cambios. Los reportes de seguridad van
en privado, como explica [SECURITY.md](SECURITY.md).

## 📜 Licencia

Distribuido bajo la licencia MIT. Consulta [LICENSE](LICENSE).
