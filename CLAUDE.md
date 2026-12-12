# CLAUDE.md — Proyecto Hackatón México 2026

> Guía para cualquier agente de IA (Claude Code, Codex, Cursor, etc.) que trabaje en este repositorio.
> Léela completa antes de tocar código. Si algo aquí choca con una instrucción directa del usuario, manda el usuario.

---

## 1. Qué estamos construyendo

> **Alcance actual (9 dic):** un motor de cobros CoDi multi-negocio en AWS con varios conectores: (1) citas con anticipo en WordPress (lo de abajo, el diferenciador); (2) forma de pago CoDi para **WooCommerce** (cuenta para el Bounty de WordPress; no hay un bounty de WooCommerce aparte); (3) app de **Shopify** (bounty aparte); (4) SDK de JS y widget web. Detalle y plan en la sección 10 y en `HANDOFF.md`.

**Plugin de WordPress de citas con anticipo pagado por CoDi.**

Un negocio de servicios (consultorio, barbería, taller, despacho) instala el plugin en su sitio WordPress:

1. El cliente elige servicio, día y hora.
2. El horario queda **apartado temporalmente** y se le cobra un **anticipo por CoDi** (push a su app bancaria, QR o link de pago).
3. Si paga dentro del tiempo límite, la cita se **confirma sola**.
4. Si no paga, el apartado **expira** y el horario se libera para otra persona.
5. El negocio ve en un panel qué citas están pagadas, pendientes o vencidas.

Concurso: **Hackatón México 2026** (pey + AI Builders México + SpaceXAI).
- Entrega: **15 de diciembre de 2026, 23:59 (hora CDMX)**. Meta interna: tener todo listo el **12 de diciembre**.
- Ganadores: 19 de diciembre de 2026.
- Objetivos: **Bounty de WordPress** ($60,000 MXN, un solo ganador) **y** clasificación general (1.º $60k, 2.º $30k, 3.º $15k). Las FAQ oficiales confirman que entrar a un bounty no excluye de los premios generales.

---

## 2. Requisitos obligatorios (si se rompe uno, nos descalifican)

### 2.1 Reglas generales (hackatonmexico.com/reglas)
- Usar la **API de pey** y generar al menos un mensaje de cobro CoDi (QR, push o link) **y reaccionar a su resultado** (webhooks). Debe funcionar **en producción**. Nada simulado cuenta como integración.
- Demo **pública** (sin invitación). Si hay login, dar credenciales de prueba.
- Video de **máximo 3 minutos** mostrando el flujo completo de cobro CoDi: desde que se genera el mensaje hasta que el sistema reacciona al pago.
- Descripción de máximo 500 palabras explicando **cómo se usa la API de pey**.
- Instrucciones de prueba (máx. 1000 palabras).
- Declaración de componentes previos o de terceros.
- No usar "pey" ni "CoDi" en el nombre del producto de forma engañosa.

### 2.2 Requisitos del Bounty (pey.build/prizes)
- **Todo el backend se despliega con AWS CDK.**
- **APIs con AWS Lambda + API Gateway, funciones escritas en Python.**
- **DynamoDB** como base de datos del backend (si guarda datos; nosotros sí guardamos).
- Al entregar, escribir en los comentarios de la postulación que participamos en el **Bounty de WordPress**.
- Si se gana el bounty, los derechos patrimoniales de ese desarrollo pasan al patrocinador. El usuario ya lo sabe y lo acepta.

### 2.3 Rúbrica del jurado (decide todas las prioridades)
| Criterio | Peso | Qué significa para nosotros |
|---|---|---|
| Uso de CoDi y API de pey | **30%** | Usar QR **y** push **y** link de pago, webhooks firmados, metadata, cuenta bancaria destino. Es además el primer criterio de desempate. |
| Impacto y relevancia | 25% | Problema real: citas que se apartan y no se pagan (inasistencias). Cero comisiones con CoDi. Segundo criterio de desempate. |
| Ejecución técnica | 15% | Código limpio, infraestructura como código, verificación de firmas, idempotencia, pruebas. |
| Experiencia y diseño | 15% | Flujo de reserva claro en celular, panel de admin entendible. |
| Originalidad | 15% | Nadie más está haciendo citas con anticipo. |

---

## 3. Arquitectura

### 3.0 Criterio que manda
Si ganamos el bounty, el proyecto pasa a **pey**, que lo quiere integrar a sus servicios. Por eso la arquitectura se elige pensando en **lo que le conviene operar y mantener a pey**, no en lo más cómodo para el hackatón:

- **Su mismo stack.** La especificación OpenAPI pública de pey usa un autorizador llamado `dev-PublicApiLambdaAuthorizer`, o sea que su propia API corre en API Gateway + Lambda. Y el bounty pide CDK + Lambda en Python + DynamoDB. Construimos igual que ellos: **serverless en AWS**, para que lo puedan desplegar en su cuenta sin aprender nada nuevo.
- **Multi-negocio (multi-tenant) desde el inicio.** pey no va a tener un solo cliente: muchos sitios WordPress usarán el mismo backend. Cada sitio es un "tenant" con sus propias credenciales.
- **Lógica de negocio independiente de la tecnología** (arquitectura hexagonal / puertos y adaptadores), para que pey pueda reutilizar el núcleo con Shopify, otros CMS o su propio panel cambiando solo los adaptadores.
- **Calidad de producto, no de demo:** infraestructura como código, pruebas automáticas, logs estructurados, contrato OpenAPI, documentación de despliegue y operación.

### 3.1 Vista general

```
[Cliente en el navegador]
        │  reserva
        ▼
[Sitio WordPress + plugin]  ── agenda: servicios, horarios, citas (MySQL de WP)
        │  1. pide crear cobro (HTTPS, firma HMAC del tenant)
        ▼
[API Gateway → Lambdas Python]  ── "Motor de cobros" multi-tenant (de pey)
        │  2. llama a la API de pey con la llave del tenant (QR / push / link)
        │  3. guarda el cobro en DynamoDB
        ▼
[pey / CoDi / Banxico]
        │  4. webhook "pago recibido" (Standard Webhooks)
        ▼
[Lambda de webhooks]  ── verifica firma, idempotencia, actualiza DynamoDB
        │  5. evento → callback firmado al sitio del tenant (con reintentos)
        ▼
[WordPress]  ── confirma la cita
```

- **WordPress nunca llama a pey directamente.** Todo cobro pasa por el motor de cobros (requisito del bounty y punto único de control para pey).
- Respaldo: si el callback falla, el navegador y el panel consultan el estado al motor (polling contra DynamoDB, nunca contra pey).
- El dinero va directo de la cuenta del cliente a la CLABE del negocio vía CoDi. Nuestro sistema **nunca custodia fondos**.

### 3.2 Motor de cobros (backend AWS, Python 3.12) — hexagonal

```
backend/src/citas_cobros/
├── domain/          # Entidades y reglas puras: Charge, Tenant, estados, transiciones válidas. Sin AWS, sin HTTP.
├── application/     # Casos de uso: CreateCharge, ProcessPeyWebhook, GetChargeStatus, NotifyTenant, RegisterTenant.
│   └── ports/       # Interfaces: PaymentProvider, ChargeRepository, TenantRepository, TenantNotifier, SecretStore, Clock.
├── adapters/        # Implementaciones: PeyClient (urllib), DynamoDB repos, notificador HTTP, Secrets Manager/KMS.
└── entrypoints/     # Handlers de Lambda: traducen API Gateway/eventos ↔ casos de uso. Delgados.
```

- Reglas: `domain` no importa nada de `adapters` ni de `boto3`. Los casos de uso reciben puertos por inyección. Así se prueban sin AWS.
- **DynamoDB single-table** (patrón recomendado por AWS): `PK/SK` para tenants, cobros, eventos de webhook (idempotencia con escritura condicional) e índices secundarios para buscar por `transactionId` y por tenant.
- Secretos de cada tenant: **SSM Parameter Store, tipo SecureString, llave administrada `alias/aws/ssm`**, un parámetro JSON por negocio en `/citas-cobros/{env}/tenants/{tenantId}/secrets` con `pey_api_key`, `pey_webhook_secret`, `site_signing_secret`. Se eligió sobre Secrets Manager porque Secrets Manager cuesta 0.40 USD por secreto al mes (para pey, con cientos de negocios, sería un costo por cliente) y una llave KMS propia cuesta 1 USD al mes; Parameter Store estándar con la llave administrada no tiene costo. Nunca en texto plano ni en logs.
- Observabilidad: logs JSON propios (`entrypoints/logs.py`, una línea por evento, sin secretos ni celulares) y alarmas de CloudWatch (errores de Lambdas y cola de fallidos) hacia un tema SNS. Se descartó Powertools para no depender de una capa externa; el código usa solo librería estándar + `boto3`.
- Contrato de la API propia en `backend/openapi.yaml`.

### 3.3 Infraestructura (AWS CDK en Python)
- Un stack por entorno (`dev`, `prod`) parametrizado; nombres sin cuentas ni ARNs fijos, para que pey lo despliegue en su cuenta con `cdk deploy`.
- Recursos: API Gateway (REST), Lambdas, tabla DynamoDB (con PITR), parámetros SSM SecureString, alarmas básicas de CloudWatch, colas de reintento (SQS + DLQ) para los callbacks a sitios.
- Mínimo privilegio en IAM por Lambda.

### 3.4 Plugin de WordPress (PHP 8.1+)
Sigue las convenciones oficiales de WordPress para que pueda publicarse en el directorio de plugins de WordPress.org:

- **WordPress Coding Standards** (PHPCS), textos traducibles (`__()`, dominio de texto), compatible con PHP 8.1–8.3.
- Clases con **namespace y autoload PSR-4 vía Composer**, capas ligeras:
  - `Domain/` reglas de agenda (disponibilidad, apartado, expiración, confirmación).
  - `Application/` casos de uso (BookAppointment, ConfirmFromCallback, ExpireHolds).
  - `Infrastructure/` repositorios `$wpdb`, cliente HTTP del motor de cobros (`wp_remote_*`), WP-Cron para expirar apartados.
  - `Http/` endpoints REST del plugin y shortcode/bloque de reserva.
  - `Admin/` pantallas de configuración y panel de citas.
- Tablas propias creadas al **activar** el plugin (`dbDelta`), con versión de esquema y migraciones; `uninstall.php` limpia datos solo si el admin lo elige.
- Vistas en `templates/`, sin lógica de negocio.

### 3.5 Calidad
- Pruebas: **pytest** (dominio y casos de uso sin AWS; adaptadores con dobles de prueba) y **PHPUnit** para el plugin.
- Lint: `ruff` (Python), PHPCS con WordPress Coding Standards.
- CI en **GitHub Actions**: lint + pruebas + `cdk synth` en cada push.
- Versionado semántico y `CHANGELOG.md`.

---

## 4. Estructura de carpetas (objetivo)

```
hakaton/
├── CLAUDE.md
├── README.md                    # qué es, cómo se instala, cómo se despliega
├── CHANGELOG.md
├── .gitignore
├── .github/workflows/ci.yml
├── backend/                     # Motor de cobros (Python 3.12)
│   ├── src/citas_cobros/        # domain / application / adapters / entrypoints
│   ├── tests/
│   ├── openapi.yaml
│   └── pyproject.toml
├── infra/                       # AWS CDK (Python)
│   ├── app.py
│   ├── stacks/
│   └── requirements.txt
├── plugin/citas-anticipo/       # Plugin de WordPress
│   ├── citas-anticipo.php
│   ├── src/                     # Domain / Application / Infrastructure / Http / Admin
│   ├── templates/
│   ├── assets/
│   ├── tests/
│   ├── composer.json
│   ├── readme.txt               # formato WordPress.org
│   └── uninstall.php
└── docs/                        # arquitectura, despliegue, operación, entrega del hackatón
```

El nombre `citas-anticipo` es provisional. Decidir nombre final con el usuario.

---

## 5. API de pey — datos verificados (docs.pey.mx, 8 dic 2026)

- Base URL: `https://api.pey.mx` (solo producción; el sandbox está "próximamente"). Probar con montos de **$0.01 MXN**.
- Auth: `Authorization: Bearer <API_KEY>`.
- `POST /codi/qr` → `amount`, `concept` (≤40), `expiration` (0 o ≥360 s), `numRef` (1–7 dígitos), `generateImage`, `bankAccountId`, `metadata`.
- `POST /codi/pn` (push) → `amount` (>0), `phoneNumber` (10 dígitos), `concept`, `expiration` (≥360 s, default 360), `numRef`, `bankAccountId`, `metadata`.
- `POST /payment-link/create` → `amount`, `successUrl`, `backUrl` (HTTPS), `clientReferenceId`, `metadata`, `hasTip`, `isMultiplePayments`.
- `GET /payment-link/{id}`, `GET /transaction/{id}`, `POST /bank-account`, `GET /bank-account/{id}`.
- Webhooks: header `webhook-signature`, formato **Standard Webhooks**. Evento de ejemplo: `codi.qr.payment_received`.
- `metadata`: ≤50 pares, llaves ≤40 caracteres, valores ≤500. Usarla para guardar `booking_id` y `site_id`.
- Las cuentas gratuitas tienen límite de solicitudes: no hacer polling agresivo contra pey (el polling va contra nuestro backend, que lee DynamoDB).
- **Consecuencia de diseño:** el apartado mínimo de una cita debe ser ≥ 6 minutos (expiración mínima de 360 s).

- Webhooks (verificado 8 dic): se registran **en el portal** (Desarrollador → engrane de la API key), **un webhook por API key**. Por eso cada negocio tiene su propia URL: `/webhooks/pey/{tenantId}` con su propio secreto.
- Eventos documentados: `codi.qr.payment_received` (trae `codiQrId` = id que devolvió `POST /codi/qr`), `codi.pn.payment_received` (trae `transactionId` = el que devolvió `POST /codi/pn`), `payment_link.status_updated` (trae `paymentLinkId`, `status` PROCESSING/PARTIAL/PAID y `transactions`). Campos comunes: `amount`, `datePaid` (Unix s), `transactionId`, `metadata`, `apiKeyId`, `type`.
- No hay eventos documentados de pago rechazado o vencido: el vencimiento lo decide nuestro sistema.
- Consultas de respaldo (para conciliar si un webhook se pierde): `GET /transaction/codi/qr/{idc}`, `GET /transaction/api-key?nextToken=`, `GET /transaction/bank-account/{id}`.
- Errores de pey: cuerpo `{"error": {"message", "type", "requestId"}}`. 429 = `CALL_LIMIT_REACHED` (límite del periodo de la cuenta gratuita). Guardar siempre el `requestId` en logs.
- Prueba real del 8 dic: con la llave del usuario, `GET /transaction/{id inexistente}` responde **404** (autenticado); con una llave inválida responde **403**. La llave funciona.

Antes de implementar un endpoint, **leer su página de referencia actual** en docs.pey.mx; esta tabla puede quedar desactualizada.

---

## 6. Reglas de trabajo (obligatorias)

1. **No suponer nada de la PC del usuario** (rutas, versiones, archivos, configuración). Verificarlo con herramientas o preguntarle.
2. **Atacar la causa raíz**. Prohibido arreglar errores a base de parches pequeños o de correr lo mismo una y otra vez a ver si pasa.
3. **Avanzar por partes pequeñas y verificables.** No generar todo el proyecto de golpe. Cada parte se prueba antes de seguir.
4. **Autoauditoría:** al terminar cada parte, revisar esta lista de reglas y confirmar que se cumplieron.
5. Si algo ya se verificó y validó y hay que corregirlo, corregirlo directamente sin preguntar.
6. **Comunicación con el usuario: español sencillo**, sin modismos ni jerga técnica innecesaria. En trabajo técnico, explicar qué se hizo, por qué y con qué evidencia, sin recortar el contexto necesario.
7. Ningún "ya funciona" sin evidencia (salida de la prueba, captura, respuesta real de la API).
8. **Ediciones verificadas:** al modificar archivos con reemplazos de texto, comprobar que cada reemplazo se aplicó exactamente una vez y detenerse si no (el 9 dic dos reemplazos fallaron en silencio porque el formateador había cambiado el texto, y uno dejó el cliente de pey mandando GET como POST).
9. **Después de `cdk deploy`, esperar ~1 minuto** antes de probar rutas nuevas de API Gateway: mientras se propagan responden 403 (visto el 9 dic).
10. Si la sesión se reinicia, antes de sobrescribir archivos de la PC del usuario se leen y se compara su huella con la última versión conocida.

---

## 7. Seguridad y secretos

- **Nunca** escribir llaves en el código ni subirlas a Git: API key de pey, secreto de webhooks, secreto HMAC WordPress↔AWS, credenciales de AWS.
- En AWS: secretos en **SSM Parameter Store (SecureString)**, leídos por las Lambdas con permiso solo a su ruta.
- En WordPress: secretos guardados en opciones del plugin desde el panel (no en archivos del repo).
- Verificar **siempre** la firma del webhook de pey antes de procesarlo, y la firma HMAC del callback hacia WordPress.
- **Idempotencia:** un mismo webhook puede llegar dos veces; procesar cada transacción una sola vez (llave condicional en DynamoDB).
- WordPress: `nonce` en formularios, `current_user_can` en el admin, `sanitize_*` al recibir y `esc_*` al imprimir, `$wpdb->prepare` en cada consulta.
- `.gitignore` debe excluir `.env`, `cdk.out/`, `node_modules/`, `__pycache__/`, `vendor/`, volcados `.sql`.

---

## 8. Referencia: proyecto previo del usuario (NovaCommerce)

El usuario tiene un e-commerce propio en PHP puro + MySQL con Mercado Pago, Stripe y PayPal. Se usa **solo como referencia**, no se copia código ni datos.

Ideas que sí reutilizamos:
- Tabla de **checkouts pendientes con fecha de expiración** → equivale a nuestro "apartado temporal de cita".
- **Bitácora de webhooks** (guardar cada evento recibido y si se procesó) → la replicamos en DynamoDB y en el panel.
- Revisar si un webhook ya se procesó antes de actuar → idempotencia.

Lo que mejoramos respecto a ese proyecto:
- Verificar la firma de todos los webhooks.
- Separar lógica de entrada (handlers/controladores) de la lógica de negocio.
- No crear tablas dentro de los manejadores de peticiones; las tablas se crean al activar el plugin y la infraestructura con CDK.

**No** copiar a este repo el `.env` ni el volcado `.sql` de ese proyecto: pueden contener datos reales.

---

## 9. Entorno local

Verificado el 8 dic 2026 en la PC del usuario (Windows, `desktop-3jnbra2`), con comandos reales:

| Herramienta | Estado |
|---|---|
| PHP | 8.2.12 (XAMPP, `C:\xampp\php\php.exe`). Extensiones: curl, gd, json, mbstring, mysqli, openssl, pdo_mysql, zip. **Faltan** `intl` y `sodium` (no bloquean). |
| MariaDB | 10.4.32 (XAMPP), usuario `root` sin contraseña (solo local). Apache y MySQL **los enciende el usuario desde el panel de XAMPP**. Nunca iniciarlos a mano en segundo plano (el 8 dic se hizo y el panel no pudo encender Apache porque el puerto 80 estaba ocupado por ese proceso oculto). |
| Python | 3.12.3, pip 26.3 |
| Node / npm | v24.16.0 / 11.13.0 |
| Git | 2.56.0 |
| Composer | 2.8.11 |
| WordPress | 7.2 es_MX instalado el 8 dic en `C:\xampp\htdocs\citasdemo` → http://localhost/citasdemo (BD `citasdemo`, usuario admin `admin`). `WP_DEBUG` y `WP_DEBUG_LOG` activos, log en `wp-content/debug.log`. Enlaces permanentes `/%postname%/` con `.htaccess` escrito a mano (WP-CLI no puede generarlo en XAMPP). Página de reserva: http://localhost/citasdemo/reserva-tu-cita/ |
| AWS CLI | 2.43.4 en `C:\Program Files\Amazon\AWSCLIV2\aws.exe` (instalado 8 dic). Perfil por defecto = usuario IAM `hackaton-dev`, región `us-east-1`. **Nunca** imprimir ni registrar las llaves. |
| AWS CDK | 2.1149.0 (npm global, instalado 8 dic) |
| WP-CLI | 3.0.1 en `C:\xampp\php\wp-cli.phar` (atajo `C:\xampp\php\wp.bat`) |

- Carpeta del proyecto: `C:\xampp\htdocs\hakaton`.
- Decisión: las Lambdas usan **solo la librería estándar de Python + `boto3`** (ya incluido en Lambda) y **Powertools como Layer público de AWS**. Así CDK no necesita Docker para empaquetar dependencias.
- Los webhooks de pey llegan al backend de AWS (es público), así que no hace falta exponer la PC para eso.
- El callback de AWS hacia WordPress **no puede llegar a localhost**: en local se usa el polling de respaldo; para la demo final, WordPress va en un hosting público.

---

## 10. Estado y pendientes

- [x] Registro en pey.build.
- [ ] Equipo creado en pey.build.
- [ ] **URGENTE** Cuenta bancaria en portal.pey.mx: la CLABE de Mercado Pago fue rechazada ("CoDi no se encuentra habilitado para este banco"). Usar un banco con CoDi (BBVA, Banco Azteca, BanCoppel, Banorte, Santander, HSBC, Citibanamex) o la cuenta de pruebas publicada por pey. La activación tarda ~5 días hábiles.
- [x] API key de pey (modo live) guardada en `/citas-cobros/dev/tenants/tn_demo/secrets` (SSM SecureString), verificada contra la API. **Se compartió en el chat: generar una nueva antes de la entrega final** y guardarla directo en SSM sin mostrarla.
- [x] Webhook registrado en el portal de pey y su secreto guardado en SSM (los pagos reales del 9 dic llegaron por webhook).
- [x] Cuenta de AWS creada por el usuario.
- [ ] Confirmar con los organizadores qué se espera exactamente en el Bounty de WordPress (pregunta enviada en Discord #hackatón-méxico el 8 dic).
- [x] Verificar el entorno local (sección 9).
- [x] Instalar WordPress local en XAMPP.
- [x] Instalar AWS CLI y AWS CDK.
- [x] Credenciales de AWS: usuario IAM `hackaton-dev` (AdministratorAccess), región `us-east-1`. Verificado con `aws sts get-caller-identity` el 8 dic. La primera llave se expuso en una captura y fue eliminada; solo existe la llave nueva.
- [x] `cdk bootstrap` completado en la cuenta del usuario, `us-east-1` (stack `CDKToolkit`), 8 dic.
- [x] Presupuesto "My Zero-Spend Budget" (1 USD) con alerta creado en AWS Budgets, 8 dic.
- [x] Repositorio Git iniciado (rama `main`, sin commits todavía; el usuario decide cuándo hacer commit).
- [x] Dominio del motor de cobros (`backend/src/citas_cobros/domain`): `Money`, `PhoneNumber`, `Charge` con estados PENDING/PAID/EXPIRED/CANCELED/NEEDS_REVIEW. 42 pruebas pytest pasando y ruff sin errores (8 dic). Entorno virtual en `backend/.venv`.
- [x] Casos de uso y puertos (`application/`): CreateCharge, HandlePaymentWebhook, GetChargeStatus (vence al consultar), CancelCharge; entidad `Tenant`. Fakes en memoria en `tests/application/fakes.py`. Total 70 pruebas pasando en Python 3.12 de la PC del usuario, ruff sin errores (8 dic).
- [x] Adaptador de pey (`adapters/pey.py`): crear QR, push y link; traducir webhooks `codi.qr.payment_received`, `codi.pn.payment_received`, `payment_link.status_updated`; errores con `type` y `requestId`; montos sin float. Verificador Standard Webhooks (`adapters/standard_webhooks.py`) validado contra el vector oficial de las librerías del estándar. 110 pruebas pasando en la PC del usuario (8 dic).
- [x] Prueba real `scripts/smoke_pey.py` (8 dic): pey respondió **400 INVALID_STATE "API key does not have CoDi enabled"** (requestId IGZPbg9DoAMEYXg=). La llave autentica bien, pero la cuenta **todavía no tiene CoDi habilitado** porque no hay cuenta bancaria activa. **Bloqueante para cobros reales:** registrar CLABE de un banco con CoDi (tarda ~5 días hábiles) o usar la cuenta de pruebas publicada por pey.
- [x] Adaptadores AWS (8 dic): `adapters/dynamodb.py` (una sola tabla PK/SK, ítems de idempotencia y de id-de-pey→cobro con lectura consistente, bloqueo optimista por `version`, transacciones, TTL `ttl` para eventos), `adapters/ssm_secrets.py` (caché 5 min, valida id del negocio), `adapters/sqs_publisher.py` (mensaje sin datos personales). Probados con moto, incluido un flujo completo crear→webhook→pagado. 131 pruebas pasando en la PC del usuario.
- [x] Entrypoints (8 dic): `api_handler` (POST /v1/charges, GET /v1/charges/{id}, POST /v1/charges/{id}/cancel), `webhook_handler` (POST /webhooks/pey/{tenantId}), `notifier_handler` (SQS → POST firmado con Standard Webhooks al sitio, respuesta parcial de lote). Autenticación del sitio en `entrypoints/site_auth.py`: encabezados `X-Citas-Tenant`, `X-Citas-Request-Id`, `X-Citas-Timestamp`, `X-Citas-Signature: v1,<base64 HMAC-SHA256>` sobre `"{requestId}.{ts}.{METODO} {ruta}\n{cuerpo}"`; la ruta va **sin la etapa** (`/v1/charges`, no `/dev/v1/charges`). 149 pruebas backend.
- [x] Infraestructura CDK (`infra/`), 6 pruebas de plantilla. **Desplegada el 8 dic** en la cuenta 195275669643, `us-east-1`, stack `CitasCobros-dev`:
  - API: `https://jyesnblpsd.execute-api.us-east-1.amazonaws.com/dev/`
  - Webhook de pey para el negocio demo: `https://jyesnblpsd.execute-api.us-east-1.amazonaws.com/dev/webhooks/pey/tn_demo`
  - Tabla `citas-cobros-dev`, cola `citas-cobros-dev-notify` (+ DLQ).
  - Desplegar: en `infra/`, anteponer `infra\.venv\Scripts` al PATH y correr `cdk deploy -c env=dev --outputs-file cdk-outputs-dev.json`.
- [x] Negocio demo `tn_demo` registrado en la tabla (callback provisional a localhost: los avisos fallarán y llegarán a la DLQ hasta que WordPress esté en un hosting público).
- [x] Prueba de punta a punta en AWS (`scripts/smoke_api.py`, 8 dic): sin firma → 401; webhook falso → 401; cobro firmado → la API llegó hasta pey y devolvió 502 `INVALID_STATE` "API key does not have CoDi enabled"; el cobro quedó CANCELED con el motivo en DynamoDB. Todo el camino funciona; solo falta que pey habilite CoDi.
- [x] Webhook `.../dev/webhooks/pey/tn_demo` registrado en pey; secreto en SSM.
- [x] **Cuenta de pruebas de pey** (8 dic): la documentación (`create-an-api-key`, paso 2) publica una cuenta bancaria de prueba que se activa al instante (CLABE 012180015826225713, Ramón Orraca Lascurain). **Cada API key debe ligarse a una cuenta de pago `codi`**; la primera llave del usuario no tenía cuenta ligada y por eso pey respondía "API key does not have CoDi enabled". Nueva llave ligada a la cuenta de prueba guardada en SSM; `smoke_pey.py` creó un QR CoDi real (IDC 357b265c26). Lección: leer cada página de la documentación completa antes de diagnosticar.
- [x] Webhook registrado para la llave nueva (es uno por llave); secreto guardado con `scripts/set_webhook_secret.ps1`. **Al rotar la llave antes de la entrega hay que registrar el webhook otra vez y guardar el nuevo secreto.**
- [x] Plugin de WordPress `plugin/citas-anticipo` (8 dic): servicios, horario semanal, apartado con candado MySQL, cobro vía motor (QR y push), página de pago con QR y contador, consulta automática cada 3 s, avisos firmados del motor (`/wp-json/citas-anticipo/v1/callback`), tarea programada cada 5 min para apartados vencidos, panel de citas/servicios/ajustes con "Probar conexión". 21 pruebas PHPUnit (incluye vectores de firma idénticos al backend Python). Enlazado con unión de directorio en `C:\xampp\htdocs\citasdemo\wp-content\plugins\citas-anticipo`; página "Reserva tu cita" (ID 5) con `[citas_anticipo]`; configuración local con `scripts/wp-dev-setup.php`.
- [x] Prueba real desde WordPress (8 dic): reserva → motor en AWS → pey → QR CoDi real; mismo horario rechazado (422); horario ya no aparece; sin nonce → 403.
- [x] **PAGO REAL DE PUNTA A PUNTA (9 dic, 10:46 hora CDMX)**: el usuario pagó $0.01 con Santander escaneando el QR de la página de reserva (clave de rastreo 2026120940014CODI0000494765970). Evidencia: pey registró la transacción `01M9DV6E07S2JBB1B2CVAQA879` (PAID, CODI, API_CODI_QR, con nuestro `chargeId` y `bookingRef` en `externalMetadata`); la Lambda de webhooks la procesó 5 s después (`outcome: processed`); el cobro `ch_da2db4e73780433ba47038ab2b772881` quedó PAID en DynamoDB; la cita #6 quedó CONFIRMED en WordPress y la pantalla cambió sola.
  - Intento previo (8 dic) con otro banco: la app del banco respondió "Operación no realizada" y el pago nunca llegó a pey (0 transacciones). No es falla del sistema; el vencimiento y la liberación del horario funcionaron bien.
  - La DLQ tiene 6 avisos fallidos: son los callbacks a `localhost`, que Amazon no puede alcanzar. Se resolverá al publicar WordPress en un hosting; después, vaciar la DLQ.
- [ ] WordPress en hosting público para que lleguen los avisos del motor (en local se usa la consulta automática).

### Alcance ampliado (decidido con el usuario el 9 dic)
Objetivo: ofrecer lo mismo que Cuadra (competidor que no usa las tecnologías obligatorias del bounty) y mejorarlo, sin copiar su código ni su diseño. Orden: mejoras al motor → WooCommerce → Shopify → SDK y widget → demo pública, documentación y video. Las citas con anticipo se mantienen como diferenciador. Sin terminal de caja ni MCP por ahora.

- [x] **Mejoras al motor (9 dic), desplegadas y probadas en vivo:**
  - Confirmación con pey: antes de marcar un pago se consulta `GET /transaction/{id}` y se exige `status=PAID`, que `payableId` (o el id) sea el mensaje de cobro del cobro y que `externalMetadata.chargeId` coincida; se usa el importe que reporta pey. Si pey aún no la tiene → 409 para que pey reintente; si no corresponde → se rechaza (`outcome: rejected`).
  - Clave de rastreo (`metadata.trackingKey`) guardada en cada pago, para conciliar contra el estado de cuenta.
  - Pagos extra: un segundo pago (o más) se registra aparte en `extra_payments` con su importe y clave de rastreo; el cobro pasa a revisión con el total recibido.
  - Modo prueba: `"mode": "test"` en el cuerpo firmado de `POST /v1/charges` usa un proveedor simulado (QR marcado "PRUEBA", nunca llama a pey); `POST /v1/charges/{id}/simulate` (opcional `amount`) simula pagos solo en cobros de prueba (en reales → 409 `NOT_IN_TEST_MODE`).
  - 177 pruebas backend + 6 de infraestructura. Prueba en vivo `scripts/smoke_test_mode.py`: cobro de prueba → PAID → pago doble → NEEDS_REVIEW con total 300.00 → simular sobre cobro real rechazado.
- [x] **Pago real por solicitud al celular (PUSH), 9 dic 12:27**: $0.01 con Santander; la confirmación con pey pasó; clave de rastreo 2026120940014CODI0000495162600 (idéntica al comprobante del banco); cita #7 CONFIRMED.
- [x] **Pasarela CoDi para WooCommerce (9 dic), plugin v0.2.0** — dentro del mismo plugin, en `src/WooCommerce/`:
  - `CodiGateway.php` (forma de pago `citas_codi`: QR y/o PUSH, minutos para pagar, modo prueba; solo con moneda MXN y plugin configurado), `BlocksSupport.php` + `assets/js/wc-blocks.js` (pago con bloques, sin compilación), `OrderPayments.php` (crea el cobro con `bookingRef = wc-{id}`, aplica estados: PAID→Procesando, EXPIRED→Cancelado, CANCELED→Fallido, NEEDS_REVIEW→En espera), `Integration.php` (registro, página de gracias con QR/contador/consulta cada 3 s en `assets/js/wc-thankyou.js`, ruta `GET /citas-anticipo/v1/orders/{id}/status?key=` protegida con la llave del pedido, acción "Simular pago CoDi" en el pedido, recuadro con folio/estado/clave de rastreo, cancelación de vencidos en el cron de 5 min). Compatibilidad declarada con HPOS y con pago con bloques.
  - `EngineClient::simulate_payment()`; el callback del motor ahora también actualiza pedidos (si el cobro no es de una cita).
  - Prueba en modo prueba con `scripts/wp-test-woocommerce.php`: pedido #13 → cobro creado (QR "PRUEBA") → simular → Procesando con clave de rastreo → pago doble → En espera con total 300.00. PHPUnit 21/21, `php -l` y `node --check` limpios.
  - **Falta:** revisar visualmente la página de pago y la de gracias en el navegador, y un pago real de $0.01 con la pasarela en modo real.
- [ ] Plugin WordPress (citas): mostrar modo prueba, botón "Simular pago", clave de rastreo y pagos extra en el panel de citas.
- [ ] **App de Shopify** (bounty aparte, $60k; mismos requisitos: CDK + Lambda Python + DynamoDB). Servidor listo y desplegado el 9 dic; falta la cuenta de Shopify del usuario.
  - **Decisión de diseño (verificada en shopify.dev el 9 dic):** una "app de pagos" oficial exige aprobación previa como Payments Partner, sin plazo de respuesta, así que no llega al 15 dic. Se usa: método de pago **manual** "CoDi" (lo crea la tienda en Configuración → Pagos) + bloque "Pagar con CoDi" en las páginas de Gracias y Estado del pedido (disponible en todos los planes salvo Starter) + **página de pago propia** (QR, solicitud al celular y link). No se usa `network_access` en el bloque porque su disponibilidad fuera de Plus es contradictoria en la documentación.
  - Al pagarse, el conector marca el pedido con `orderMarkAsPaid` (scope `write_orders`), agrega etiquetas ("CoDi pagado", "CoDi prueba", "CoDi revisar", "CoDi vencido", "CoDi pendiente") y metacampos `codi.tracking_key`, `codi.charge_id`, `codi.pay_url`.
  - Código: `backend/src/citas_shopify/` (security, clients, store, service, handler, pages + `templates/`), 37 pruebas en `backend/tests/shopify/`. La tienda es un negocio más del motor (`shp_` + hash del dominio): el conector llama a la API firmada del motor y recibe sus avisos en `/shopify/engine-callback/{tenantId}`. El núcleo del motor no se tocó.
  - Infra: `infra/stacks/shopify_stack.py`, stack **`CitasShopify-dev`** aparte (4 pruebas). Desplegar solo ese stack: `cdk deploy CitasShopify-dev -c env=dev --exclusively --require-approval never --outputs-file cdk-outputs-shopify-dev.json` (archivo de salidas aparte para no borrar las del motor).
  - API: `https://jpo6hmxlf7.execute-api.us-east-1.amazonaws.com/dev/shopify/...` (app, api/settings, webhooks, pay/start, pay/{token}, engine-callback). Probado en vivo: estático 200, app 200, rutas que necesitan la app 503 `APP_NOT_CONFIGURED` hasta guardar sus credenciales, sin token 401.
  - Credenciales de la app de Shopify: SSM `/citas-cobros/dev/shopify/app` (`client_id`, `client_secret`), se guardan con `backend/scripts/set_shopify_app.ps1`. Token de cada tienda: `/citas-cobros/dev/shopify/shops/{shop}/token`.
  - App y bloque: carpeta `shopify/` (`shopify.app.toml` con las URL reales; `extensions/pagar-con-codi/` es **borrador** a validar con `shopify app generate extension`). Shopify CLI 5.2.3 instalada en la PC.
  - **Falta:** cuenta de Shopify y tienda de desarrollo (moneda MXN) → `shopify app config link` en `shopify/` → guardar credenciales → `shopify app deploy` → instalar en la tienda → crear método manual "CoDi" → configurar llaves de pey en la pantalla de la app → registrar el webhook del negocio `shp_…` en pey → probar en modo prueba y luego un pago real de $0.01.
- [ ] SDK de JavaScript y widget web.
- [ ] Demo pública: WordPress en hosting (el usuario tiene Hostinger) → cambiar el callback de `tn_demo` y vaciar la DLQ.
- [ ] Rotar las llaves de pey antes de la entrega (se compartieron en el chat).
- [ ] README, video de 3 min, textos de entrega.
- [ ] Decidir nombre final del plugin.
