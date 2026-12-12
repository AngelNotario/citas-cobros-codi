<?php
/**
 * Configuración del plugin (una sola opción serializada).
 *
 * @package CitasAnticipo
 */

declare(strict_types=1);

namespace CitasAnticipo;

defined( 'ABSPATH' ) || exit;

final class Settings {

	public const OPTION = 'citas_anticipo_settings';

	/** @return array<string,mixed> */
	public static function defaults(): array {
		return array(
			'engine_url'          => '',
			'tenant_id'           => '',
			'site_secret'         => '',
			'hold_minutes'        => 10,
			'step_minutes'        => 30,
			'min_notice_minutes'  => 60,
			'days_ahead'          => 30,
			'methods'             => array( 'PUSH', 'QR' ),
			'weekly_hours'        => array(
				1 => array( '09:00', '18:00' ),
				2 => array( '09:00', '18:00' ),
				3 => array( '09:00', '18:00' ),
				4 => array( '09:00', '18:00' ),
				5 => array( '09:00', '18:00' ),
				6 => array( '10:00', '14:00' ),
				7 => null,
			),
		);
	}

	/** @return array<string,mixed> */
	public static function all(): array {
		$saved = get_option( self::OPTION, array() );
		return array_replace( self::defaults(), is_array( $saved ) ? $saved : array() );
	}

	public static function get( string $key ): mixed {
		return self::all()[ $key ] ?? null;
	}

	public static function is_configured(): bool {
		$s = self::all();
		return '' !== $s['engine_url'] && '' !== $s['tenant_id'] && '' !== $s['site_secret'];
	}

	/**
	 * Limpia lo que llega del formulario de ajustes.
	 *
	 * @param array<string,mixed> $input Datos del formulario.
	 * @return array<string,mixed>
	 */
	public static function sanitize( array $input ): array {
		$current = self::all();
		$clean   = $current;

		$url = esc_url_raw( trim( (string) ( $input['engine_url'] ?? '' ) ), array( 'https' ) );
		if ( '' !== $url ) {
			$clean['engine_url'] = trailingslashit( $url );
		}
		$tenant = sanitize_key( (string) ( $input['tenant_id'] ?? '' ) );
		if ( '' !== $tenant ) {
			$clean['tenant_id'] = $tenant;
		}
		// El secreto solo se reemplaza si escriben uno nuevo (el campo se muestra vacío).
		$secret = trim( (string) ( $input['site_secret'] ?? '' ) );
		if ( '' !== $secret ) {
			$clean['site_secret'] = $secret;
		}

		$clean['hold_minutes']       = max( 6, min( 60, (int) ( $input['hold_minutes'] ?? $current['hold_minutes'] ) ) );
		$clean['step_minutes']       = max( 5, min( 240, (int) ( $input['step_minutes'] ?? $current['step_minutes'] ) ) );
		$clean['min_notice_minutes'] = max( 0, min( 10080, (int) ( $input['min_notice_minutes'] ?? $current['min_notice_minutes'] ) ) );
		$clean['days_ahead']         = max( 1, min( 180, (int) ( $input['days_ahead'] ?? $current['days_ahead'] ) ) );

		$methods          = array_values( array_intersect( array( 'PUSH', 'QR' ), (array) ( $input['methods'] ?? array() ) ) );
		$clean['methods'] = $methods ? $methods : array( 'QR' );

		$hours = array();
		for ( $d = 1; $d <= 7; $d++ ) {
			$open  = (string) ( $input['weekly_hours'][ $d ]['open'] ?? '' );
			$close = (string) ( $input['weekly_hours'][ $d ]['close'] ?? '' );
			$valid = preg_match( '/^([01]\d|2[0-3]):[0-5]\d$/', $open ) && preg_match( '/^([01]\d|2[0-3]):[0-5]\d$/', $close ) && $open < $close;
			$hours[ $d ] = ( ! empty( $input['weekly_hours'][ $d ]['enabled'] ) && $valid ) ? array( $open, $close ) : null;
		}
		$clean['weekly_hours'] = $hours;

		return $clean;
	}
}
