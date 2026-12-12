<?php
/**
 * Pantallas de administración: Citas, Servicios y Ajustes.
 *
 * @package CitasAnticipo
 */

declare(strict_types=1);

namespace CitasAnticipo\Admin;

use CitasAnticipo\Domain\BookingStatus;
use CitasAnticipo\Http\RestController;
use CitasAnticipo\Infrastructure\BookingRepository;
use CitasAnticipo\Infrastructure\EngineClient;
use CitasAnticipo\Infrastructure\EngineError;
use CitasAnticipo\Infrastructure\ServiceRepository;
use CitasAnticipo\Settings;
use DateTimeImmutable;
use DateTimeZone;

defined( 'ABSPATH' ) || exit;

final class AdminPages {

	private const CAP = 'manage_options';

	public function register(): void {
		add_action( 'admin_menu', array( $this, 'menu' ) );
		add_action( 'admin_post_citas_anticipo_save_service', array( $this, 'save_service' ) );
		add_action( 'admin_post_citas_anticipo_save_settings', array( $this, 'save_settings' ) );
		add_action( 'admin_post_citas_anticipo_test_connection', array( $this, 'test_connection' ) );
	}

	public function menu(): void {
		add_menu_page( __( 'Citas', 'citas-anticipo' ), __( 'Citas', 'citas-anticipo' ), self::CAP, 'citas-anticipo', array( $this, 'bookings_page' ), 'dashicons-calendar-alt', 26 );
		add_submenu_page( 'citas-anticipo', __( 'Citas', 'citas-anticipo' ), __( 'Citas', 'citas-anticipo' ), self::CAP, 'citas-anticipo', array( $this, 'bookings_page' ) );
		add_submenu_page( 'citas-anticipo', __( 'Servicios', 'citas-anticipo' ), __( 'Servicios', 'citas-anticipo' ), self::CAP, 'citas-anticipo-services', array( $this, 'services_page' ) );
		add_submenu_page( 'citas-anticipo', __( 'Ajustes', 'citas-anticipo' ), __( 'Ajustes', 'citas-anticipo' ), self::CAP, 'citas-anticipo-settings', array( $this, 'settings_page' ) );
	}

	// ── Citas ───────────────────────────────────────────────────────────────

	public function bookings_page(): void {
		$status   = isset( $_GET['status'] ) ? sanitize_key( wp_unslash( $_GET['status'] ) ) : ''; // phpcs:ignore WordPress.Security.NonceVerification
		$status   = in_array( strtoupper( $status ), array( 'HOLD', 'CONFIRMED', 'EXPIRED', 'CANCELED', 'NEEDS_REVIEW' ), true ) ? strtoupper( $status ) : null;
		$rows     = ( new BookingRepository() )->latest( $status );
		$tz       = wp_timezone();
		$utc      = new DateTimeZone( 'UTC' );
		$base_url = admin_url( 'admin.php?page=citas-anticipo' );
		?>
		<div class="wrap">
			<h1><?php esc_html_e( 'Citas', 'citas-anticipo' ); ?></h1>
			<?php if ( ! Settings::is_configured() ) : ?>
				<div class="notice notice-warning"><p>
					<?php esc_html_e( 'Falta conectar el servicio de cobros.', 'citas-anticipo' ); ?>
					<a href="<?php echo esc_url( admin_url( 'admin.php?page=citas-anticipo-settings' ) ); ?>"><?php esc_html_e( 'Ir a Ajustes', 'citas-anticipo' ); ?></a>
				</p></div>
			<?php endif; ?>
			<ul class="subsubsub">
				<li><a href="<?php echo esc_url( $base_url ); ?>" class="<?php echo null === $status ? 'current' : ''; ?>"><?php esc_html_e( 'Todas', 'citas-anticipo' ); ?></a> |</li>
				<?php foreach ( array( BookingStatus::CONFIRMED, BookingStatus::HOLD, BookingStatus::NEEDS_REVIEW, BookingStatus::EXPIRED, BookingStatus::CANCELED ) as $i => $s ) : ?>
					<li><a href="<?php echo esc_url( add_query_arg( 'status', strtolower( $s ), $base_url ) ); ?>" class="<?php echo $s === $status ? 'current' : ''; ?>"><?php echo esc_html( BookingStatus::label( $s ) ); ?></a><?php echo $i < 4 ? ' |' : ''; ?></li>
				<?php endforeach; ?>
			</ul>
			<table class="widefat striped" style="margin-top:1em">
				<thead><tr>
					<th><?php esc_html_e( 'Fecha y hora', 'citas-anticipo' ); ?></th>
					<th><?php esc_html_e( 'Servicio', 'citas-anticipo' ); ?></th>
					<th><?php esc_html_e( 'Cliente', 'citas-anticipo' ); ?></th>
					<th><?php esc_html_e( 'Anticipo', 'citas-anticipo' ); ?></th>
					<th><?php esc_html_e( 'Estado', 'citas-anticipo' ); ?></th>
					<th><?php esc_html_e( 'Nota', 'citas-anticipo' ); ?></th>
				</tr></thead>
				<tbody>
				<?php if ( ! $rows ) : ?>
					<tr><td colspan="6"><?php esc_html_e( 'Todavía no hay citas.', 'citas-anticipo' ); ?></td></tr>
				<?php endif; ?>
				<?php foreach ( $rows as $row ) : ?>
					<?php $start = ( new DateTimeImmutable( $row['start_utc'], $utc ) )->setTimezone( $tz ); ?>
					<tr>
						<td><?php echo esc_html( wp_date( 'D j M Y, H:i', $start->getTimestamp() ) ); ?></td>
						<td><?php echo esc_html( (string) $row['service_name'] ); ?></td>
						<td><?php echo esc_html( $row['customer_name'] ); ?><br><small><?php echo esc_html( $row['customer_phone'] ); ?> <?php echo esc_html( $row['customer_email'] ); ?></small></td>
						<td>$<?php echo esc_html( number_format_i18n( (float) $row['deposit'], 2 ) ); ?> <small>(<?php echo esc_html( 'PUSH' === $row['payment_method'] ? __( 'celular', 'citas-anticipo' ) : 'QR' ); ?>)</small></td>
						<td><strong><?php echo esc_html( BookingStatus::label( $row['status'] ) ); ?></strong></td>
						<td><small><?php echo esc_html( $row['status_note'] ); ?></small></td>
					</tr>
				<?php endforeach; ?>
				</tbody>
			</table>
		</div>
		<?php
	}

	// ── Servicios ───────────────────────────────────────────────────────────

	public function services_page(): void {
		$repo    = new ServiceRepository();
		$edit_id = isset( $_GET['edit'] ) ? absint( $_GET['edit'] ) : 0; // phpcs:ignore WordPress.Security.NonceVerification
		$editing = $edit_id ? $repo->find( $edit_id ) : null;
		$values  = $editing ?? array( 'name' => '', 'duration_minutes' => 30, 'price' => '', 'deposit' => '', 'active' => true );
		?>
		<div class="wrap">
			<h1><?php esc_html_e( 'Servicios', 'citas-anticipo' ); ?></h1>
			<?php $this->notice(); ?>
			<table class="widefat striped" style="max-width:900px">
				<thead><tr>
					<th><?php esc_html_e( 'Servicio', 'citas-anticipo' ); ?></th>
					<th><?php esc_html_e( 'Duración', 'citas-anticipo' ); ?></th>
					<th><?php esc_html_e( 'Precio', 'citas-anticipo' ); ?></th>
					<th><?php esc_html_e( 'Anticipo', 'citas-anticipo' ); ?></th>
					<th><?php esc_html_e( 'Activo', 'citas-anticipo' ); ?></th>
					<th></th>
				</tr></thead>
				<tbody>
				<?php foreach ( $repo->all( false ) as $s ) : ?>
					<tr>
						<td><?php echo esc_html( $s['name'] ); ?></td>
						<td><?php echo esc_html( (string) $s['duration_minutes'] ); ?> min</td>
						<td>$<?php echo esc_html( $s['price'] ); ?></td>
						<td>$<?php echo esc_html( $s['deposit'] ); ?></td>
						<td><?php echo $s['active'] ? '✓' : '—'; ?></td>
						<td><a href="<?php echo esc_url( add_query_arg( 'edit', $s['id'] ) ); ?>"><?php esc_html_e( 'Editar', 'citas-anticipo' ); ?></a></td>
					</tr>
				<?php endforeach; ?>
				</tbody>
			</table>

			<h2><?php echo $editing ? esc_html__( 'Editar servicio', 'citas-anticipo' ) : esc_html__( 'Agregar servicio', 'citas-anticipo' ); ?></h2>
			<form method="post" action="<?php echo esc_url( admin_url( 'admin-post.php' ) ); ?>">
				<input type="hidden" name="action" value="citas_anticipo_save_service">
				<input type="hidden" name="id" value="<?php echo esc_attr( (string) $edit_id ); ?>">
				<?php wp_nonce_field( 'citas_anticipo_save_service' ); ?>
				<table class="form-table">
					<tr><th><label for="ca-name"><?php esc_html_e( 'Nombre', 'citas-anticipo' ); ?></label></th>
						<td><input id="ca-name" name="name" class="regular-text" required maxlength="120" value="<?php echo esc_attr( $values['name'] ); ?>"></td></tr>
					<tr><th><label for="ca-duration"><?php esc_html_e( 'Duración (minutos)', 'citas-anticipo' ); ?></label></th>
						<td><input id="ca-duration" name="duration_minutes" type="number" min="5" max="600" step="5" required value="<?php echo esc_attr( (string) $values['duration_minutes'] ); ?>"></td></tr>
					<tr><th><label for="ca-price"><?php esc_html_e( 'Precio (MXN)', 'citas-anticipo' ); ?></label></th>
						<td><input id="ca-price" name="price" type="number" min="0" step="0.01" required value="<?php echo esc_attr( (string) $values['price'] ); ?>"></td></tr>
					<tr><th><label for="ca-deposit"><?php esc_html_e( 'Anticipo (MXN)', 'citas-anticipo' ); ?></label></th>
						<td><input id="ca-deposit" name="deposit" type="number" min="0.01" step="0.01" required value="<?php echo esc_attr( (string) $values['deposit'] ); ?>">
						<p class="description"><?php esc_html_e( 'Lo que el cliente paga por CoDi para confirmar la cita.', 'citas-anticipo' ); ?></p></td></tr>
					<tr><th><?php esc_html_e( 'Activo', 'citas-anticipo' ); ?></th>
						<td><label><input type="checkbox" name="active" value="1" <?php checked( (bool) $values['active'] ); ?>> <?php esc_html_e( 'Se puede reservar', 'citas-anticipo' ); ?></label></td></tr>
				</table>
				<?php submit_button( $editing ? __( 'Guardar cambios', 'citas-anticipo' ) : __( 'Agregar servicio', 'citas-anticipo' ) ); ?>
			</form>
		</div>
		<?php
	}

	public function save_service(): void {
		$this->guard( 'citas_anticipo_save_service' );
		// phpcs:disable WordPress.Security.NonceVerification -- verificado en guard().
		$price   = round( max( 0, (float) ( $_POST['price'] ?? 0 ) ), 2 );
		$deposit = round( max( 0, (float) ( $_POST['deposit'] ?? 0 ) ), 2 );
		$data    = array(
			'name'             => sanitize_text_field( wp_unslash( $_POST['name'] ?? '' ) ),
			'duration_minutes' => max( 5, min( 600, absint( $_POST['duration_minutes'] ?? 30 ) ) ),
			'price'            => number_format( $price, 2, '.', '' ),
			'deposit'          => number_format( $deposit, 2, '.', '' ),
			'active'           => ! empty( $_POST['active'] ),
		);
		$id = absint( $_POST['id'] ?? 0 );
		// phpcs:enable
		if ( '' === $data['name'] || $deposit < 0.01 ) {
			$this->redirect( 'citas-anticipo-services', 'error', __( 'Nombre y anticipo son obligatorios.', 'citas-anticipo' ) );
		}
		( new ServiceRepository() )->save( $data, $id ? $id : null );
		$this->redirect( 'citas-anticipo-services', 'success', __( 'Servicio guardado.', 'citas-anticipo' ) );
	}

	// ── Ajustes ─────────────────────────────────────────────────────────────

	public function settings_page(): void {
		$s    = Settings::all();
		$days = array( 1 => 'Lunes', 2 => 'Martes', 3 => 'Miércoles', 4 => 'Jueves', 5 => 'Viernes', 6 => 'Sábado', 7 => 'Domingo' );
		?>
		<div class="wrap">
			<h1><?php esc_html_e( 'Ajustes de citas', 'citas-anticipo' ); ?></h1>
			<?php $this->notice(); ?>
			<form method="post" action="<?php echo esc_url( admin_url( 'admin-post.php' ) ); ?>">
				<input type="hidden" name="action" value="citas_anticipo_save_settings">
				<?php wp_nonce_field( 'citas_anticipo_save_settings' ); ?>

				<h2><?php esc_html_e( 'Conexión con el servicio de cobros', 'citas-anticipo' ); ?></h2>
				<table class="form-table">
					<tr><th><label for="ca-engine"><?php esc_html_e( 'URL del servicio', 'citas-anticipo' ); ?></label></th>
						<td><input id="ca-engine" name="s[engine_url]" type="url" class="regular-text code" placeholder="https://…execute-api…amazonaws.com/dev/" value="<?php echo esc_attr( $s['engine_url'] ); ?>"></td></tr>
					<tr><th><label for="ca-tenant"><?php esc_html_e( 'Id del negocio', 'citas-anticipo' ); ?></label></th>
						<td><input id="ca-tenant" name="s[tenant_id]" class="regular-text code" value="<?php echo esc_attr( $s['tenant_id'] ); ?>"></td></tr>
					<tr><th><label for="ca-secret"><?php esc_html_e( 'Secreto del sitio', 'citas-anticipo' ); ?></label></th>
						<td><input id="ca-secret" name="s[site_secret]" type="password" class="regular-text code" autocomplete="new-password" placeholder="<?php echo $s['site_secret'] ? esc_attr__( 'Guardado (escribe uno nuevo para cambiarlo)', 'citas-anticipo' ) : ''; ?>"></td></tr>
					<tr><th><?php esc_html_e( 'URL de avisos de este sitio', 'citas-anticipo' ); ?></th>
						<td><code><?php echo esc_html( rest_url( RestController::NAMESPACE . '/callback' ) ); ?></code>
						<p class="description"><?php esc_html_e( 'El servicio de cobros avisa aquí cuando una cita se paga o vence.', 'citas-anticipo' ); ?></p></td></tr>
				</table>

				<h2><?php esc_html_e( 'Reservas', 'citas-anticipo' ); ?></h2>
				<table class="form-table">
					<tr><th><label for="ca-hold"><?php esc_html_e( 'Tiempo para pagar (minutos)', 'citas-anticipo' ); ?></label></th>
						<td><input id="ca-hold" name="s[hold_minutes]" type="number" min="6" max="60" value="<?php echo esc_attr( (string) $s['hold_minutes'] ); ?>">
						<p class="description"><?php esc_html_e( 'Mínimo 6 minutos (límite de CoDi). Si no pagan, el horario se libera.', 'citas-anticipo' ); ?></p></td></tr>
					<tr><th><label for="ca-step"><?php esc_html_e( 'Horarios cada (minutos)', 'citas-anticipo' ); ?></label></th>
						<td><input id="ca-step" name="s[step_minutes]" type="number" min="5" max="240" step="5" value="<?php echo esc_attr( (string) $s['step_minutes'] ); ?>"></td></tr>
					<tr><th><label for="ca-notice"><?php esc_html_e( 'Anticipación mínima (minutos)', 'citas-anticipo' ); ?></label></th>
						<td><input id="ca-notice" name="s[min_notice_minutes]" type="number" min="0" max="10080" value="<?php echo esc_attr( (string) $s['min_notice_minutes'] ); ?>"></td></tr>
					<tr><th><label for="ca-days"><?php esc_html_e( 'Días a futuro que se pueden reservar', 'citas-anticipo' ); ?></label></th>
						<td><input id="ca-days" name="s[days_ahead]" type="number" min="1" max="180" value="<?php echo esc_attr( (string) $s['days_ahead'] ); ?>"></td></tr>
					<tr><th><?php esc_html_e( 'Formas de pago', 'citas-anticipo' ); ?></th>
						<td>
							<label><input type="checkbox" name="s[methods][]" value="PUSH" <?php checked( in_array( 'PUSH', $s['methods'], true ) ); ?>> <?php esc_html_e( 'Solicitud a la app del banco (celular)', 'citas-anticipo' ); ?></label><br>
							<label><input type="checkbox" name="s[methods][]" value="QR" <?php checked( in_array( 'QR', $s['methods'], true ) ); ?>> <?php esc_html_e( 'Código QR', 'citas-anticipo' ); ?></label>
						</td></tr>
				</table>

				<h2><?php esc_html_e( 'Horario de atención', 'citas-anticipo' ); ?></h2>
				<table class="form-table">
					<?php foreach ( $days as $n => $label ) : ?>
						<?php $h = $s['weekly_hours'][ $n ] ?? null; ?>
						<tr><th><?php echo esc_html( $label ); ?></th>
							<td>
								<label><input type="checkbox" name="s[weekly_hours][<?php echo (int) $n; ?>][enabled]" value="1" <?php checked( (bool) $h ); ?>> <?php esc_html_e( 'Abierto', 'citas-anticipo' ); ?></label>
								<input type="time" name="s[weekly_hours][<?php echo (int) $n; ?>][open]" value="<?php echo esc_attr( $h[0] ?? '09:00' ); ?>">
								–
								<input type="time" name="s[weekly_hours][<?php echo (int) $n; ?>][close]" value="<?php echo esc_attr( $h[1] ?? '18:00' ); ?>">
							</td></tr>
					<?php endforeach; ?>
				</table>
				<?php submit_button( __( 'Guardar ajustes', 'citas-anticipo' ) ); ?>
			</form>

			<form method="post" action="<?php echo esc_url( admin_url( 'admin-post.php' ) ); ?>">
				<input type="hidden" name="action" value="citas_anticipo_test_connection">
				<?php wp_nonce_field( 'citas_anticipo_test_connection' ); ?>
				<?php submit_button( __( 'Probar conexión', 'citas-anticipo' ), 'secondary' ); ?>
			</form>
			<p class="description"><?php esc_html_e( 'Usa el shortcode [citas_anticipo] en cualquier página para mostrar el formulario de reserva.', 'citas-anticipo' ); ?></p>
		</div>
		<?php
	}

	public function save_settings(): void {
		$this->guard( 'citas_anticipo_save_settings' );
		$input = isset( $_POST['s'] ) && is_array( $_POST['s'] ) ? wp_unslash( $_POST['s'] ) : array(); // phpcs:ignore WordPress.Security.NonceVerification, WordPress.Security.ValidatedSanitizedInput -- se sanea en Settings::sanitize().
		update_option( Settings::OPTION, Settings::sanitize( $input ), false );
		$this->redirect( 'citas-anticipo-settings', 'success', __( 'Ajustes guardados.', 'citas-anticipo' ) );
	}

	public function test_connection(): void {
		$this->guard( 'citas_anticipo_test_connection' );
		try {
			// Un cobro que no existe: si responde "no encontrado", la firma y el negocio son válidos.
			EngineClient::from_settings()->get_charge( 'ch_prueba_de_conexion' );
			$this->redirect( 'citas-anticipo-settings', 'success', __( 'Conexión correcta.', 'citas-anticipo' ) );
		} catch ( EngineError $e ) {
			if ( 404 === $e->http_status ) {
				$this->redirect( 'citas-anticipo-settings', 'success', __( 'Conexión correcta: el servicio reconoció a este sitio.', 'citas-anticipo' ) );
			}
			$message = 401 === $e->http_status
				? __( 'El servicio rechazó la firma: revisa el id del negocio y el secreto.', 'citas-anticipo' )
				: sprintf( /* translators: %s: error message */ __( 'No se pudo conectar: %s', 'citas-anticipo' ), $e->getMessage() );
			$this->redirect( 'citas-anticipo-settings', 'error', $message );
		}
	}

	// ── Utilidades ──────────────────────────────────────────────────────────

	private function guard( string $action ): void {
		if ( ! current_user_can( self::CAP ) ) {
			wp_die( esc_html__( 'No tienes permiso.', 'citas-anticipo' ), 403 );
		}
		check_admin_referer( $action );
	}

	private function redirect( string $page, string $type, string $message ): never {
		set_transient( 'citas_anticipo_notice_' . get_current_user_id(), array( $type, $message ), 60 );
		wp_safe_redirect( admin_url( 'admin.php?page=' . $page ) );
		exit;
	}

	private function notice(): void {
		$key    = 'citas_anticipo_notice_' . get_current_user_id();
		$notice = get_transient( $key );
		if ( ! is_array( $notice ) ) {
			return;
		}
		delete_transient( $key );
		printf(
			'<div class="notice notice-%1$s is-dismissible"><p>%2$s</p></div>',
			'error' === $notice[0] ? 'error' : 'success',
			esc_html( (string) $notice[1] )
		);
	}
}
