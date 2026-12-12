<?php
/**
 * API REST del plugin (namespace citas-anticipo/v1).
 *
 * Públicas (formulario de reserva):
 *   GET  /services
 *   GET  /slots?service_id=&date=YYYY-MM-DD
 *   POST /bookings              (requiere encabezado X-CA-Nonce)
 *   GET  /bookings/{token}
 * Del motor de cobros:
 *   POST /callback              (firmado con Standard Webhooks)
 *
 * @package CitasAnticipo
 */

declare(strict_types=1);

namespace CitasAnticipo\Http;

use CitasAnticipo\Application\BookingError;
use CitasAnticipo\Application\BookingService;
use CitasAnticipo\Infrastructure\ServiceRepository;
use CitasAnticipo\Infrastructure\Signer;
use CitasAnticipo\Settings;
use CitasAnticipo\WooCommerce\OrderPayments;
use WP_Error;
use WP_REST_Request;
use WP_REST_Response;

defined( 'ABSPATH' ) || exit;

final class RestController {

	public const NAMESPACE    = 'citas-anticipo/v1';
	public const NONCE_ACTION = 'citas_anticipo_book';
	private const RATE_LIMIT  = 10; // reservas por hora por IP

	public function register(): void {
		register_rest_route(
			self::NAMESPACE,
			'/services',
			array(
				'methods'             => 'GET',
				'callback'            => array( $this, 'services' ),
				'permission_callback' => '__return_true',
			)
		);
		register_rest_route(
			self::NAMESPACE,
			'/slots',
			array(
				'methods'             => 'GET',
				'callback'            => array( $this, 'slots' ),
				'permission_callback' => '__return_true',
				'args'                => array(
					'service_id' => array( 'required' => true, 'type' => 'integer', 'minimum' => 1 ),
					'date'       => array( 'required' => true, 'type' => 'string', 'pattern' => '^\d{4}-\d{2}-\d{2}$' ),
				),
			)
		);
		register_rest_route(
			self::NAMESPACE,
			'/bookings',
			array(
				'methods'             => 'POST',
				'callback'            => array( $this, 'create_booking' ),
				'permission_callback' => array( $this, 'check_booking_nonce' ),
			)
		);
		register_rest_route(
			self::NAMESPACE,
			'/bookings/(?P<token>[a-f0-9]{32})',
			array(
				'methods'             => 'GET',
				'callback'            => array( $this, 'booking_status' ),
				'permission_callback' => '__return_true',
			)
		);
		register_rest_route(
			self::NAMESPACE,
			'/callback',
			array(
				'methods'             => 'POST',
				'callback'            => array( $this, 'callback' ),
				'permission_callback' => '__return_true', // la autenticación es la firma
			)
		);
	}

	public function services(): WP_REST_Response {
		$list = array_map(
			static fn ( array $s ) => array(
				'id'       => $s['id'],
				'name'     => $s['name'],
				'duration' => $s['duration_minutes'],
				'price'    => $s['price'],
				'deposit'  => $s['deposit'],
			),
			array_filter( ( new ServiceRepository() )->all(), static fn ( $s ) => (float) $s['deposit'] >= 0.01 )
		);
		return new WP_REST_Response( array_values( $list ) );
	}

	public function slots( WP_REST_Request $request ): WP_REST_Response|WP_Error {
		try {
			$slots = BookingService::make()->slots( (int) $request['service_id'], (string) $request['date'] );
		} catch ( BookingError | \InvalidArgumentException $e ) {
			return new WP_Error( 'citas_invalid', $e->getMessage(), array( 'status' => 400 ) );
		}
		return new WP_REST_Response( array( 'slots' => $slots ) );
	}

	public function check_booking_nonce( WP_REST_Request $request ): bool|WP_Error {
		$nonce = (string) $request->get_header( 'x_ca_nonce' );
		if ( ! wp_verify_nonce( $nonce, self::NONCE_ACTION ) ) {
			return new WP_Error( 'citas_forbidden', __( 'Recarga la página e intenta de nuevo.', 'citas-anticipo' ), array( 'status' => 403 ) );
		}
		return true;
	}

	public function create_booking( WP_REST_Request $request ): WP_REST_Response|WP_Error {
		if ( ! Settings::is_configured() ) {
			return new WP_Error( 'citas_not_configured', __( 'Las reservas en línea no están disponibles por ahora.', 'citas-anticipo' ), array( 'status' => 503 ) );
		}
		$limit_key = 'citas_rl_' . md5( (string) ( $_SERVER['REMOTE_ADDR'] ?? '' ) ); // phpcs:ignore WordPress.Security.ValidatedSanitizedInput
		$count     = (int) get_transient( $limit_key );
		if ( $count >= self::RATE_LIMIT ) {
			return new WP_Error( 'citas_rate_limited', __( 'Demasiados intentos. Espera un momento.', 'citas-anticipo' ), array( 'status' => 429 ) );
		}
		set_transient( $limit_key, $count + 1, HOUR_IN_SECONDS );

		$params = (array) $request->get_json_params();
		try {
			$view = BookingService::make()->book(
				array(
					'service_id' => (string) ( $params['service_id'] ?? '' ),
					'start'      => (string) ( $params['start'] ?? '' ),
					'name'       => (string) ( $params['name'] ?? '' ),
					'phone'      => (string) ( $params['phone'] ?? '' ),
					'email'      => (string) ( $params['email'] ?? '' ),
					'method'     => (string) ( $params['method'] ?? '' ),
				)
			);
		} catch ( BookingError $e ) {
			return new WP_Error( 'citas_booking_failed', $e->getMessage(), array( 'status' => 422, 'reason' => $e->code_name ) );
		} catch ( \RuntimeException $e ) {
			return new WP_Error( 'citas_busy', $e->getMessage(), array( 'status' => 503 ) );
		}
		return new WP_REST_Response( $view, 201 );
	}

	public function booking_status( WP_REST_Request $request ): WP_REST_Response|WP_Error {
		$view = BookingService::make()->status( (string) $request['token'] );
		if ( null === $view ) {
			return new WP_Error( 'citas_not_found', __( 'Cita no encontrada.', 'citas-anticipo' ), array( 'status' => 404 ) );
		}
		$response = new WP_REST_Response( $view );
		$response->header( 'Cache-Control', 'no-store' );
		return $response;
	}

	public function callback( WP_REST_Request $request ): WP_REST_Response|WP_Error {
		$secret = (string) Settings::get( 'site_secret' );
		$body   = (string) $request->get_body();
		$headers = array(
			'webhook-id'        => (string) $request->get_header( 'webhook_id' ),
			'webhook-timestamp' => (string) $request->get_header( 'webhook_timestamp' ),
			'webhook-signature' => (string) $request->get_header( 'webhook_signature' ),
		);
		if ( '' === $secret || ! Signer::verify_webhook( $headers, $body, $secret, time() ) ) {
			return new WP_Error( 'citas_unauthorized', 'Firma inválida.', array( 'status' => 401 ) );
		}
		$payload = json_decode( $body, true );
		if ( ! is_array( $payload ) ) {
			return new WP_Error( 'citas_bad_request', 'JSON inválido.', array( 'status' => 400 ) );
		}
		$found = BookingService::make()->apply_callback( $payload );
		if ( ! $found && class_exists( 'WooCommerce' ) ) {
			// El cobro puede ser de un pedido de WooCommerce en lugar de una cita.
			$charge = is_array( $payload['charge'] ?? null ) ? $payload['charge'] : array();
			$order  = OrderPayments::find_order_by_charge( (string) ( $charge['id'] ?? '' ) );
			if ( $order ) {
				OrderPayments::make()->apply( $order, $charge, isset( $charge['version'] ) ? (int) $charge['version'] : null );
				$found = true;
			}
		}
		// 200 aunque no exista la cita: reintentar no lo va a arreglar.
		return new WP_REST_Response( array( 'ok' => true, 'matched' => $found ) );
	}
}
