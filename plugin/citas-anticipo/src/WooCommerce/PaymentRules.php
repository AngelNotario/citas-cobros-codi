<?php
/**
 * Reglas puras de la pasarela CoDi de WooCommerce (sin WordPress; se prueban con PHPUnit).
 *
 * @package CitasAnticipo
 */

declare(strict_types=1);

namespace CitasAnticipo\WooCommerce;

final class PaymentRules {

	/**
	 * Estado del pedido de WooCommerce que corresponde a un estado del cobro.
	 * PAID se maneja aparte (payment_complete decide Procesando o Completado).
	 */
	public static function order_status_for_charge( string $charge_status ): ?string {
		return match ( $charge_status ) {
			'EXPIRED'      => 'cancelled',
			'CANCELED'     => 'failed',
			'NEEDS_REVIEW' => 'on-hold',
			default        => null,
		};
	}

	/**
	 * Método y celular válidos para el cobro.
	 * - Si el método pedido no está activo, se usa el primero activo.
	 * - Si no hay celular, se usa el del pedido.
	 * - Un número con prefijo 52 (12 dígitos) se deja en sus 10 dígitos.
	 *
	 * @param string[] $enabled       Métodos activos en la pasarela.
	 * @param string   $method        Método que eligió el cliente.
	 * @param string   $phone         Celular que escribió el cliente.
	 * @param string   $billing_phone Celular de facturación del pedido.
	 * @return array{0:string,1:string}
	 */
	public static function normalize_choice( array $enabled, string $method, string $phone, string $billing_phone ): array {
		$enabled = array_values( $enabled ) ?: array( 'QR' );
		$method  = strtoupper( $method );
		if ( ! in_array( $method, $enabled, true ) ) {
			$method = $enabled[0];
		}
		$digits = preg_replace( '/\D+/', '', $phone ) ?? '';
		if ( '' === $digits ) {
			$digits = preg_replace( '/\D+/', '', $billing_phone ) ?? '';
		}
		if ( 12 === strlen( $digits ) && str_starts_with( $digits, '52' ) ) {
			$digits = substr( $digits, 2 );
		}
		return array( $method, $digits );
	}
}
