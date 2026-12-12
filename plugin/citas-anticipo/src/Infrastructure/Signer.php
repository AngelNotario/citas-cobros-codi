<?php
/**
 * Firmas compartidas con el motor de cobros. Código puro (sin WordPress).
 *
 * - Peticiones del sitio al motor: esquema v1 propio que firma también método y ruta.
 * - Avisos del motor al sitio: Standard Webhooks (https://www.standardwebhooks.com).
 *
 * @package CitasAnticipo
 */

declare(strict_types=1);

namespace CitasAnticipo\Infrastructure;

final class Signer {

	public const TOLERANCE_SECONDS = 300;

	public static function sign_request( string $secret, string $request_id, int $timestamp, string $method, string $path, string $body ): string {
		$content = $request_id . '.' . $timestamp . '.' . strtoupper( $method ) . ' ' . $path . "\n" . $body;
		return 'v1,' . base64_encode( hash_hmac( 'sha256', $content, self::key( $secret ), true ) ); // phpcs:ignore WordPress.PHP.DiscouragedPHPFunctions.obfuscation_base64_encode
	}

	public static function sign_webhook( string $secret, string $webhook_id, int $timestamp, string $body ): string {
		$content = $webhook_id . '.' . $timestamp . '.' . $body;
		return 'v1,' . base64_encode( hash_hmac( 'sha256', $content, self::key( $secret ), true ) ); // phpcs:ignore WordPress.PHP.DiscouragedPHPFunctions.obfuscation_base64_encode
	}

	/**
	 * Verifica un aviso firmado con Standard Webhooks.
	 *
	 * @param array<string,string> $headers Encabezados (cualquier combinación de mayúsculas).
	 */
	public static function verify_webhook( array $headers, string $body, string $secret, int $now ): bool {
		$lower = array_change_key_case( $headers, CASE_LOWER );
		$id    = (string) ( $lower['webhook-id'] ?? '' );
		$ts    = (string) ( $lower['webhook-timestamp'] ?? '' );
		$sigs  = (string) ( $lower['webhook-signature'] ?? '' );
		if ( '' === $id || '' === $sigs || ! ctype_digit( $ts ) ) {
			return false;
		}
		if ( abs( $now - (int) $ts ) > self::TOLERANCE_SECONDS ) {
			return false;
		}
		try {
			$expected = self::sign_webhook( $secret, $id, (int) $ts, $body );
		} catch ( \InvalidArgumentException $e ) {
			return false;
		}
		foreach ( explode( ' ', $sigs ) as $candidate ) {
			if ( hash_equals( $expected, $candidate ) ) {
				return true;
			}
		}
		return false;
	}

	private static function key( string $secret ): string {
		$raw = str_starts_with( $secret, 'whsec_' ) ? substr( $secret, 6 ) : $secret;
		$key = base64_decode( $raw, true ); // phpcs:ignore WordPress.PHP.DiscouragedPHPFunctions.obfuscation_base64_decode
		if ( false === $key || '' === $key ) {
			throw new \InvalidArgumentException( 'Secreto mal formado.' );
		}
		return $key;
	}
}
