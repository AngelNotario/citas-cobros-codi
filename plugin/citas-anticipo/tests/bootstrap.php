<?php
/**
 * Arranque de pruebas unitarias: solo clases puras, sin cargar WordPress.
 */
declare(strict_types=1);

define( 'ABSPATH', __DIR__ . '/' );

if ( ! function_exists( '__' ) ) {
	function __( string $text, string $domain = 'default' ): string { // phpcs:ignore
		return $text;
	}
}

require_once dirname( __DIR__ ) . '/vendor/autoload.php';
