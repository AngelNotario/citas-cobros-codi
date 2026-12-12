<?php
/**
 * Shortcode [citas_anticipo]: formulario de reserva con pago de anticipo.
 *
 * @package CitasAnticipo
 */

declare(strict_types=1);

namespace CitasAnticipo\Http;

use CitasAnticipo\Settings;

defined( 'ABSPATH' ) || exit;

final class Shortcode {

	public const TAG = 'citas_anticipo';

	public function register(): void {
		add_shortcode( self::TAG, array( $this, 'render' ) );
		// En 'init' (no en wp_enqueue_scripts): los temas de bloques ejecutan el shortcode
		// ANTES de wp_enqueue_scripts, y pasar datos a un script no registrado se pierde en silencio.
		add_action( 'init', array( $this, 'register_assets' ) );
	}

	public function register_assets(): void {
		wp_register_style( 'citas-anticipo', CITAS_ANTICIPO_URL . 'assets/css/booking.css', array(), citas_anticipo_asset_version( 'assets/css/booking.css' ) );
		wp_register_script( 'citas-anticipo-qr', CITAS_ANTICIPO_URL . 'assets/vendor/qrcode.js', array(), '1.4.4', true );
		wp_register_script( 'citas-anticipo', CITAS_ANTICIPO_URL . 'assets/js/booking.js', array( 'citas-anticipo-qr' ), citas_anticipo_asset_version( 'assets/js/booking.js' ), true );
	}

	public function render(): string {
		if ( ! Settings::is_configured() ) {
			return current_user_can( 'manage_options' )
				? '<p>' . esc_html__( 'Configura el plugin en Citas › Ajustes para activar las reservas.', 'citas-anticipo' ) . '</p>'
				: '';
		}
		wp_enqueue_style( 'citas-anticipo' );
		wp_enqueue_script( 'citas-anticipo' );
		$config = array(
			'api'       => esc_url_raw( rest_url( RestController::NAMESPACE ) ),
			'nonce'     => wp_create_nonce( RestController::NONCE_ACTION ),
			// Con sesión iniciada, la API REST de WordPress trata la petición como anónima si no
			// lleva el nonce 'wp_rest'; entonces el nonce de reserva (creado para el usuario) no cuadra.
			'restNonce' => wp_create_nonce( 'wp_rest' ),
			'methods'   => array_values( (array) Settings::get( 'methods' ) ),
			'daysAhead' => (int) Settings::get( 'days_ahead' ),
			'timezone'  => wp_timezone_string(),
			'locale'    => str_replace( '_', '-', get_locale() ),
		);
		$added = wp_add_inline_script( 'citas-anticipo', 'window.CitasAnticipo = ' . wp_json_encode( $config ) . ';', 'before' );
		if ( ! $added ) {
			// Nunca fallar en silencio: deja rastro en el log de depuración.
			error_log( 'citas-anticipo: no se pudo adjuntar la configuración al script.' ); // phpcs:ignore WordPress.PHP.DevelopmentFunctions
		}
		ob_start();
		include CITAS_ANTICIPO_DIR . 'templates/booking-form.php';
		return (string) ob_get_clean();
	}
}
