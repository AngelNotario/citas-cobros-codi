<?php
/**
 * Plugin Name:       Citas con Anticipo (CoDi)
 * Description:       Cobros CoDi sin comisión para WordPress: citas con anticipo que se confirman solas y forma de pago CoDi para WooCommerce (QR o solicitud a la app bancaria).
 * Version:           0.2.0
 * Requires at least: 6.4
 * Requires PHP:      8.1
 * WC requires at least: 8.5
 * WC tested up to:  11.3
 * Author:            Angel Notario
 * License:           GPL-2.0-or-later
 * License URI:       https://www.gnu.org/licenses/gpl-2.0.html
 * Text Domain:       citas-anticipo
 * Domain Path:       /languages
 *
 * @package CitasAnticipo
 */

declare(strict_types=1);

defined( 'ABSPATH' ) || exit;

define( 'CITAS_ANTICIPO_VERSION', '0.2.0' );
define( 'CITAS_ANTICIPO_FILE', __FILE__ );

/**
 * Versión de un recurso (CSS/JS) para evitar que el navegador use copias viejas.
 * Usa la fecha de modificación del archivo; si no puede leerla, usa la versión del plugin.
 */
function citas_anticipo_asset_version( string $relative ): string {
	$path = CITAS_ANTICIPO_DIR . $relative;
	$time = is_readable( $path ) ? filemtime( $path ) : false;
	return false !== $time ? (string) $time : CITAS_ANTICIPO_VERSION;
}
define( 'CITAS_ANTICIPO_DIR', plugin_dir_path( __FILE__ ) );
define( 'CITAS_ANTICIPO_URL', plugin_dir_url( __FILE__ ) );

// Autocarga PSR-4 propia: el plugin no necesita Composer para funcionar en producción.
spl_autoload_register(
	static function ( string $class ): void {
		$prefix = 'CitasAnticipo\\';
		if ( 0 !== strncmp( $class, $prefix, strlen( $prefix ) ) ) {
			return;
		}
		$relative = str_replace( '\\', DIRECTORY_SEPARATOR, substr( $class, strlen( $prefix ) ) );
		$file     = CITAS_ANTICIPO_DIR . 'src' . DIRECTORY_SEPARATOR . $relative . '.php';
		if ( is_readable( $file ) ) {
			require_once $file;
		}
	}
);

\CitasAnticipo\Installer::register_schedule();
\CitasAnticipo\WooCommerce\Integration::declare_compatibility();

register_activation_hook( __FILE__, array( \CitasAnticipo\Installer::class, 'activate' ) );
register_deactivation_hook( __FILE__, array( \CitasAnticipo\Installer::class, 'deactivate' ) );

add_action( 'plugins_loaded', array( \CitasAnticipo\Plugin::class, 'boot' ) );
