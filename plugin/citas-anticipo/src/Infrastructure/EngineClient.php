<?php
/**
 * Cliente del motor de cobros (AWS). Firma cada petición con el secreto del sitio.
 *
 * @package CitasAnticipo
 */

declare(strict_types=1);

namespace CitasAnticipo\Infrastructure;

use CitasAnticipo\Settings;

defined( 'ABSPATH' ) || exit;

final class EngineClient {

	public function __construct(
		private string $base_url,
		private string $tenant_id,
		private string $secret,
	) {}

	public static function from_settings(): self {
		$s = Settings::all();
		return new self( (string) $s['engine_url'], (string) $s['tenant_id'], (string) $s['site_secret'] );
	}

	/**
	 * @param array<string,mixed> $payload
	 * @return array<string,mixed> Cobro creado.
	 * @throws EngineError Si el motor o pey rechazan el cobro.
	 */
	public function create_charge( array $payload, string $idempotency_key ): array {
		return $this->request( 'POST', '/v1/charges', $payload, array( 'Idempotency-Key' => $idempotency_key ) );
	}

	/** @return array<string,mixed> */
	public function get_charge( string $charge_id ): array {
		return $this->request( 'GET', '/v1/charges/' . rawurlencode( $charge_id ) );
	}

	/** @return array<string,mixed> Simula el pago de un cobro en modo prueba. */
	public function simulate_payment( string $charge_id, ?string $amount = null ): array {
		$payload = null === $amount ? array() : array( 'amount' => $amount );
		return $this->request( 'POST', '/v1/charges/' . rawurlencode( $charge_id ) . '/simulate', $payload );
	}

	/** @return array<string,mixed> */
	public function cancel_charge( string $charge_id, string $reason ): array {
		return $this->request( 'POST', '/v1/charges/' . rawurlencode( $charge_id ) . '/cancel', array( 'reason' => $reason ) );
	}

	/**
	 * @param array<string,mixed>|null $payload
	 * @param array<string,string>     $extra_headers
	 * @return array<string,mixed>
	 */
	private function request( string $method, string $path, ?array $payload = null, array $extra_headers = array() ): array {
		if ( '' === $this->base_url || '' === $this->tenant_id || '' === $this->secret ) {
			throw new EngineError( __( 'El plugin no está configurado.', 'citas-anticipo' ), 0, 'NOT_CONFIGURED', false );
		}
		// Un arreglo vacío se codifica como [] y el motor exige un objeto: se manda {}.
		$body       = null === $payload ? '' : ( array() === $payload ? '{}' : (string) wp_json_encode( $payload ) );
		$request_id = wp_generate_uuid4();
		$timestamp  = time();
		$headers    = array_merge(
			array(
				'Content-Type'       => 'application/json',
				'Accept'             => 'application/json',
				'X-Citas-Tenant'     => $this->tenant_id,
				'X-Citas-Request-Id' => $request_id,
				'X-Citas-Timestamp'  => (string) $timestamp,
				// La ruta firmada no lleva la etapa (/dev): es la que ve API Gateway.
				'X-Citas-Signature'  => Signer::sign_request( $this->secret, $request_id, $timestamp, $method, $path, $body ),
			),
			$extra_headers
		);

		$response = wp_remote_request(
			rtrim( $this->base_url, '/' ) . $path,
			array(
				'method'  => $method,
				'headers' => $headers,
				'body'    => '' === $body ? null : $body,
				'timeout' => 25,
			)
		);
		if ( is_wp_error( $response ) ) {
			throw new EngineError( __( 'No se pudo conectar con el servicio de cobros.', 'citas-anticipo' ), 0, 'NETWORK', true );
		}

		$status = (int) wp_remote_retrieve_response_code( $response );
		$data   = json_decode( (string) wp_remote_retrieve_body( $response ), true );
		$data   = is_array( $data ) ? $data : array();
		if ( $status >= 200 && $status < 300 ) {
			return $data;
		}
		$error = is_array( $data['error'] ?? null ) ? $data['error'] : array();
		throw new EngineError(
			(string) ( $error['message'] ?? 'HTTP ' . $status ),
			$status,
			(string) ( $error['type'] ?? 'UNKNOWN' ),
			(bool) ( $error['retryable'] ?? $status >= 500 )
		);
	}
}
