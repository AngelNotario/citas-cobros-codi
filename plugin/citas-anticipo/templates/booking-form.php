<?php
/**
 * Plantilla del formulario de reserva. El comportamiento vive en assets/js/booking.js.
 *
 * @package CitasAnticipo
 */

defined( 'ABSPATH' ) || exit;
?>
<div class="ca-booking" data-ca-root
	data-ca-loading="<?php echo esc_attr__( 'Consultando…', 'citas-anticipo' ); ?>"
	data-ca-empty="<?php echo esc_attr__( 'Sin horarios', 'citas-anticipo' ); ?>"
	data-ca-unavailable="<?php echo esc_attr__( 'No se pudo consultar', 'citas-anticipo' ); ?>"
	data-ca-name-message="<?php echo esc_attr__( 'Escribe tu nombre completo (mínimo 2 caracteres).', 'citas-anticipo' ); ?>"
	data-ca-phone-message="<?php echo esc_attr__( 'Escribe un celular de 10 dígitos.', 'citas-anticipo' ); ?>"
	data-ca-email-message="<?php echo esc_attr__( 'Escribe un correo válido o deja este campo vacío.', 'citas-anticipo' ); ?>">
	<ol class="ca-steps" aria-label="<?php esc_attr_e( 'Pasos de la reserva', 'citas-anticipo' ); ?>">
		<li data-ca-step-label="1" class="is-active"><?php esc_html_e( 'Servicio', 'citas-anticipo' ); ?></li>
		<li data-ca-step-label="2"><?php esc_html_e( 'Horario', 'citas-anticipo' ); ?></li>
		<li data-ca-step-label="3"><?php esc_html_e( 'Tus datos', 'citas-anticipo' ); ?></li>
		<li data-ca-step-label="4"><?php esc_html_e( 'Anticipo', 'citas-anticipo' ); ?></li>
	</ol>

	<p class="ca-alert" role="alert" hidden data-ca-error></p>

	<section data-ca-step="1">
		<h3><?php esc_html_e( '¿Qué servicio necesitas?', 'citas-anticipo' ); ?></h3>
		<div class="ca-services" data-ca-services>
			<p class="ca-muted"><?php esc_html_e( 'Cargando servicios…', 'citas-anticipo' ); ?></p>
		</div>
	</section>

	<section data-ca-step="2" hidden>
		<h3><?php esc_html_e( 'Elige día y hora', 'citas-anticipo' ); ?></h3>
		<div class="ca-week-nav">
			<button type="button" class="ca-link" data-ca-week-prev><?php esc_html_e( '← Semana anterior', 'citas-anticipo' ); ?></button>
			<button type="button" class="ca-link" data-ca-week-next><?php esc_html_e( 'Semana siguiente →', 'citas-anticipo' ); ?></button>
		</div>
		<div class="ca-week" data-ca-week aria-live="polite"></div>
		<label class="ca-field">
			<span><?php esc_html_e( 'Día', 'citas-anticipo' ); ?></span>
			<input type="date" data-ca-date required>
		</label>
		<div class="ca-slots" data-ca-slots aria-live="polite"></div>
		<button type="button" class="ca-link" data-ca-back="1"><?php esc_html_e( '← Cambiar servicio', 'citas-anticipo' ); ?></button>
	</section>

	<section data-ca-step="3" hidden>
		<h3><?php esc_html_e( 'Tus datos', 'citas-anticipo' ); ?></h3>
		<p class="ca-summary" data-ca-summary></p>
		<form data-ca-form novalidate>
			<label class="ca-field">
				<span><?php esc_html_e( 'Nombre', 'citas-anticipo' ); ?></span>
				<input type="text" name="name" autocomplete="name" required minlength="2" maxlength="120" aria-describedby="ca-name-error">
				<small class="ca-field-error" id="ca-name-error" data-ca-field-error="name" hidden></small>
			</label>
			<label class="ca-field">
				<span><?php esc_html_e( 'Celular (10 dígitos)', 'citas-anticipo' ); ?></span>
				<input type="tel" name="phone" autocomplete="tel-national" inputmode="numeric" required pattern="[0-9 ]{10,14}" aria-describedby="ca-phone-error">
				<small class="ca-field-error" id="ca-phone-error" data-ca-field-error="phone" hidden></small>
			</label>
			<label class="ca-field">
				<span><?php esc_html_e( 'Correo (opcional)', 'citas-anticipo' ); ?></span>
				<input type="email" name="email" autocomplete="email" maxlength="190" aria-describedby="ca-email-error">
				<small class="ca-field-error" id="ca-email-error" data-ca-field-error="email" hidden></small>
			</label>
			<fieldset class="ca-methods" data-ca-methods>
				<legend><?php esc_html_e( '¿Cómo quieres pagar el anticipo?', 'citas-anticipo' ); ?></legend>
				<label data-ca-method="PUSH">
					<input type="radio" name="method" value="PUSH">
					<span><strong><?php esc_html_e( 'Solicitud a mi app del banco', 'citas-anticipo' ); ?></strong>
					<small><?php esc_html_e( 'Te llega una notificación para aprobar el pago.', 'citas-anticipo' ); ?></small></span>
				</label>
				<label data-ca-method="QR">
					<input type="radio" name="method" value="QR">
					<span><strong><?php esc_html_e( 'Código QR', 'citas-anticipo' ); ?></strong>
					<small><?php esc_html_e( 'Lo escaneas con la app de tu banco.', 'citas-anticipo' ); ?></small></span>
				</label>
			</fieldset>
			<button type="submit" class="ca-button" data-ca-submit><?php esc_html_e( 'Apartar y pagar anticipo', 'citas-anticipo' ); ?></button>
			<button type="button" class="ca-link" data-ca-back="2"><?php esc_html_e( '← Cambiar horario', 'citas-anticipo' ); ?></button>
		</form>
	</section>

	<section data-ca-step="4" hidden>
		<div data-ca-pay>
			<h3><?php esc_html_e( 'Paga tu anticipo para confirmar', 'citas-anticipo' ); ?></h3>
			<p class="ca-status" role="status"><?php esc_html_e( 'Esperando pago', 'citas-anticipo' ); ?></p>
			<p class="ca-summary" data-ca-pay-summary></p>
			<div class="ca-qr" data-ca-qr hidden></div>
			<p class="ca-push" data-ca-push hidden></p>
			<p class="ca-timer"><?php esc_html_e( 'Tu horario está apartado por', 'citas-anticipo' ); ?> <strong data-ca-timer>--:--</strong></p>
			<p class="ca-muted"><?php esc_html_e( 'En cuanto pagues, esta pantalla se actualiza sola.', 'citas-anticipo' ); ?></p>
		</div>
		<div class="ca-result" data-ca-result hidden></div>
	</section>
</div>
