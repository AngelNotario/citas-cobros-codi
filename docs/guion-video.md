# Guion del video demostrativo (máximo 3 minutos)

Objetivo: mostrar el flujo de cobro CoDi completo, desde que se genera el mensaje de cobro hasta que el sistema reacciona al pago.

Antes de grabar: tener un pago de prueba listo (el servicio de prueba debe estar inactivo y el de corte de cabello activo), la app del banco abierta en el celular y la pantalla de admin de Citas lista.

| Tiempo | Escena | Qué se ve | Texto en pantalla (subtítulo) |
|---|---|---|---|
| 0:00 – 0:15 | Problema | Página de inicio del sitio | Citas que se apartan y no se pagan generan inasistencias. |
| 0:15 – 0:30 | Solución | Botón "Reservar mi cita" y pasos | Anticipo por CoDi: si paga a tiempo, la cita se confirma sola. |
| 0:30 – 1:00 | Reserva | Elegir servicio, horario y datos | El horario queda apartado mientras el cliente paga. |
| 1:00 – 1:30 | Mensaje de cobro | Pantalla "Paga tu anticipo" con QR y contador | El motor de cobros pide a pey un QR CoDi con la API. |
| 1:30 – 2:00 | Pago | Celular con la app del banco aprobando el pago | El cliente paga desde su app bancaria, sin comisiones. |
| 2:00 – 2:20 | Reacción | La pantalla cambia sola a "¡Listo! Tu cita está confirmada" | El webhook firmado de pey confirma el pago y la cita se confirma. |
| 2:20 – 2:40 | Panel | Lista de citas en el admin con estado Confirmada | El negocio ve qué citas están pagadas, pendientes o vencidas. |
| 2:40 – 3:00 | Cierre | Pedido de WooCommerce con "¡Pago recibido!" | Mismo cobro CoDi para tienda en línea. Cierre. |

Notas:
- Mostrar en pantalla el ID del cobro o la clave de rastreo cuando aparezca, porque el jurado lo puede verificar.
- No mostrar llaves, contraseñas ni la URL del panel de AWS.
- Grabar en 1080p. Windows: Win + G (Xbox Game Bar) o OBS.
- Revisar que el video dure menos de 3:00 antes de subirlo.
