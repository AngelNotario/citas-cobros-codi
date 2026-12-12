# Cómo contribuir

¡Gracias por querer mejorar este proyecto! Esta guía explica cómo preparar tu entorno y enviar cambios.

## Preparar el entorno

1. Instala Python 3.12, PHP 8.1+ con Composer y Node.js 20+ (solo si trabajas en `shopify/`).
2. Haz un fork y clona tu copia:
   ```bash
   git clone https://github.com/TU_USUARIO/hakaton.git
   cd hakaton
   ```
3. Backend (motor de cobros):
   ```bash
   cd backend
   python -m venv .venv
   .venv\Scripts\pip install -e ".[dev]"    # Linux/macOS: .venv/bin/pip
   ```
4. Plugin de WordPress:
   ```bash
   cd plugin/citas-anticipo
   composer install
   ```

## Antes de enviar un cambio

Corre las pruebas y el linter de lo que tocaste:

```bash
cd backend && pytest && ruff check .
cd plugin/citas-anticipo && vendor/bin/phpunit
```

## Convenciones

- Commits con prefijo: `feat:`, `fix:`, `docs:`, `test:`, `refactor:`, `chore:`.
- Mantén la lógica de negocio en `domain/` y `application/`, sin dependencias de AWS ni de HTTP.
- Nunca subas llaves, contraseñas ni archivos `.env`. Revisa `.gitignore` antes de hacer commit.
- Cada cambio de comportamiento necesita una prueba.
- Actualiza `CHANGELOG.md` en la sección `Sin publicar`.

## Enviar un pull request

1. Crea una rama desde `main`: `git checkout -b feat/mi-cambio`.
2. Haz commits pequeños y con sentido.
3. Abre el pull request con la plantilla. Explica qué cambia y cómo lo probaste.
