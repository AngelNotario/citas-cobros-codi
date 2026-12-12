=== Citas con Anticipo (CoDi) ===
Contributors: angelnotario
Tags: citas, reservas, codi, pagos, anticipo
Requires at least: 6.4
Tested up to: 7.2
Requires PHP: 8.1
Stable tag: 0.2.0
License: GPLv2 or later
License URI: https://www.gnu.org/licenses/gpl-2.0.html

Agenda de citas que se confirman solas cuando el cliente paga el anticipo con CoDi.

== Description ==

Reduce las citas que se apartan y no se presentan. El cliente elige servicio y horario,
paga un anticipo con CoDi (solicitud a su app bancaria o código QR) y la cita se confirma
sola. Si no paga a tiempo, el horario se libera automáticamente.

* Cobros sin comisión por transacción (CoDi, Banco de México) mediante la API de pey.
* El dinero llega directo a la cuenta CLABE del negocio; el plugin nunca custodia fondos.
* Avisos de pago firmados (Standard Webhooks) y verificación de cada petición.
* Panel con citas confirmadas, pendientes, vencidas y pagos por revisar.
* Forma de pago CoDi para WooCommerce: código QR, solicitud a la app del banco o link de pago.

== Installation ==

1. Sube la carpeta `citas-anticipo` a `wp-content/plugins` y actívalo.
2. En *Citas › Ajustes* escribe la URL del servicio de cobros, el id del negocio y el secreto del sitio. Usa *Probar conexión*.
3. En *Citas › Servicios* agrega tus servicios con su anticipo.
4. Pon el shortcode `[citas_anticipo]` en una página.

== WooCommerce ==

Requisitos: WooCommerce 8.5 o superior (probado con 11.3.1), moneda MXN y el plugin ya configurado
en *Citas › Ajustes*. El link de pago necesita que el sitio use HTTPS; en HTTP no se ofrece.

1. Activa WooCommerce y este plugin.
2. Ve a *WooCommerce › Ajustes › Pagos › CoDi (pey)*, marca *Aceptar pagos con CoDi* y elige las formas
   de pago que ofreces: código QR, solicitud al celular y/o link de pago.
3. Define cuántos minutos tiene el cliente para pagar (mínimo 6, límite de CoDi). Si no paga a tiempo,
   el pedido se cancela y el cobro vence.

Modo prueba: no mueve dinero. Los QR de prueba no se pueden pagar; el pedido se paga con el botón
*Simular pago CoDi (modo prueba)* que aparece en el pedido del panel.

Estados del pedido: el pago confirmado por pey pasa el pedido a Procesando; un cobro vencido lo cancela;
un cobro cancelado lo marca como Fallido; si llega un pago de más, queda En espera para revisión.
La clave de rastreo de cada pago se guarda en el pedido para conciliarla con el estado de cuenta.

El link de pago abre la página segura de pey. Según la documentación de pey, esa página puede ofrecer
además otras formas de pago además de CoDi.

== Third party ==

Incluye `assets/vendor/qrcode.js` (qrcode-generator de Kazuhiko Arase, licencia MIT) para dibujar el QR en el navegador.

== Changelog ==

= 0.2.0 =
* Forma de pago CoDi para WooCommerce: QR, solicitud al celular y link de pago (HTTPS).
* Confirmación de pagos con pey antes de marcar el pedido como pagado.
* Pagos de más quedan en revisión con el total recibido.
* Modo prueba y botón de simulación en el pedido.

= 0.1.0 =
* Primera versión para Hackatón México 2026.
