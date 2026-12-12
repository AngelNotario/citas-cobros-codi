<?php
/**
 * Conecta todas las piezas con WordPress.
 *
 * @package CitasAnticipo
 */

declare(strict_types=1);

namespace CitasAnticipo;

use CitasAnticipo\Admin\AdminPages;
use CitasAnticipo\Application\BookingService;
use CitasAnticipo\Http\RestController;
use CitasAnticipo\Http\Shortcode;
use CitasAnticipo\WooCommerce\Integration;
use CitasAnticipo\WooCommerce\OrderPayments;

defined( 'ABSPATH' ) || exit;

final class Plugin {

	public static function boot(): void {
		load_plugin_textdomain( 'citas-anticipo', false, dirname( plugin_basename( CITAS_ANTICIPO_FILE ) ) . '/languages' );
		Installer::maybe_migrate();

		Installer::ensure_cron();
		add_action(
			Installer::CRON_HOOK,
			static function (): void {
				if ( Settings::is_configured() ) {
					BookingService::make()->sync_expired_holds();
					if ( class_exists( 'WooCommerce' ) ) {
						OrderPayments::make()->sync_overdue();
					}
				}
			}
		);

		add_action( 'rest_api_init', array( new RestController(), 'register' ) );
		( new Integration() )->register();
		( new Shortcode() )->register();
		if ( is_admin() ) {
			( new AdminPages() )->register();
		}
	}
}
