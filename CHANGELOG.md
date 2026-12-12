# Changelog

Todos los cambios notables de este proyecto se documentan aquí.
El formato sigue [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y el versionado es [semántico](https://semver.org/lang/es/).

## Sin publicar

### Añadido
- Documentación del repositorio: LICENSE (MIT), CONTRIBUTING, SECURITY, CODE_OF_CONDUCT y docs/ARQUITECTURA.md.
- CI en GitHub Actions: pruebas y lint del backend, pruebas de infraestructura y PHPUnit del plugin.
- Plantillas de issues y de pull request.

## [0.2.0] - 2026-12-09

### Añadido
- Pasarela de pago CoDi para WooCommerce (QR, solicitud al celular y link de pago).
- Modo prueba con proveedor simulado en el motor de cobros.
- Confirmación del pago con la API de pey (`GET /transaction/{id}`) antes de marcar un cobro como pagado.
- Registro de la clave de rastreo y de pagos extra (revisión manual).

## [0.1.0] - 2026-12-08

### Añadido
- Motor de cobros en Python 3.12 (arquitectura hexagonal) con DynamoDB, SQS y SSM.
- Infraestructura con AWS CDK (API Gateway, Lambda, DynamoDB, alarmas).
- Plugin de WordPress para reservas con anticipo CoDi.
