# Declaración de componentes previos y de terceros

Este proyecto se desarrolló durante la Hackatón México 2026. Lista de componentes de terceros y de trabajo previo que usa.

## Componentes de terceros

| Componente | Uso | Licencia |
|---|---|---|
| WordPress | Base del sitio y del plugin | GPL-2.0-or-later |
| WooCommerce | Pasarela de pago CoDi para pedidos | GPL-3.0 |
| Twenty Twenty-Five | Tema visual del sitio | GPL-2.0-or-later |
| All-in-One WP Migration | Solo para copiar el sitio de prueba a Hostinger; se desactiva después | GPL-3.0 |
| pey API | Cobros CoDi (QR, solicitud al celular, link de pago) y webhooks | Servicio de terceros |
| AWS (Lambda, API Gateway, DynamoDB, SQS, SSM, CloudWatch) | Motor de cobros | Servicio de terceros |
| AWS CDK, boto3 | Infraestructura y acceso a AWS desde Python | Apache-2.0 |
| Python 3.12, pytest, ruff, moto | Backend y pruebas | Varias (ver cada paquete) |
| PHPUnit, Composer | Pruebas y dependencias del plugin | BSD-3-Clause / MIT |
| Hostinger | Hosting del sitio público | Servicio de terceros |

## Trabajo previo

- Ninguna parte del código se copió de otros proyectos.
- El proyecto se construyó durante la hackatón, a partir de cero.

## Uso de inteligencia artificial

El código se desarrolló con asistencia de herramientas de IA (Claude y Codex) y se revisó y probó a mano.
