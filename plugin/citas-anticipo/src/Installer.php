<?php
/**
 * Creación y actualización de tablas, y tareas programadas.
 *
 * @package CitasAnticipo
 */

declare(strict_types=1);

namespace CitasAnticipo;

defined( 'ABSPATH' ) || exit;

final class Installer {

	public const SCHEMA_VERSION = '1';
	public const CRON_HOOK      = 'citas_anticipo_sync_holds';

	public const CRON_SCHEDULE = 'citas_anticipo_5min';

	/**
	 * Registra el intervalo de 5 minutos. Debe engancharse al cargar el archivo del plugin
	 * (no en plugins_loaded), porque la activación ocurre después de ese evento y
	 * wp_schedule_event() falla si el intervalo todavía no existe.
	 */
	public static function register_schedule(): void {
		add_filter(
			'cron_schedules',
			static function ( array $schedules ): array {
				$schedules[ self::CRON_SCHEDULE ] = array(
					'interval' => 5 * MINUTE_IN_SECONDS,
					'display'  => 'Cada 5 minutos (Citas con anticipo)',
				);
				return $schedules;
			}
		);
	}

	public static function activate(): void {
		self::migrate();
		self::ensure_cron();
	}

	/** Programa la tarea si falta (también se llama en cada carga por si se perdió). */
	public static function ensure_cron(): void {
		if ( ! wp_next_scheduled( self::CRON_HOOK ) ) {
			wp_schedule_event( time() + 60, self::CRON_SCHEDULE, self::CRON_HOOK );
		}
	}

	public static function deactivate(): void {
		wp_clear_scheduled_hook( self::CRON_HOOK );
	}

	/** Se llama en cada carga: solo hace algo si cambió la versión del esquema. */
	public static function maybe_migrate(): void {
		if ( get_option( 'citas_anticipo_schema' ) !== self::SCHEMA_VERSION ) {
			self::migrate();
		}
	}

	public static function migrate(): void {
		global $wpdb;
		require_once ABSPATH . 'wp-admin/includes/upgrade.php';

		$charset  = $wpdb->get_charset_collate();
		$services = $wpdb->prefix . 'ca_services';
		$bookings = $wpdb->prefix . 'ca_bookings';

		// dbDelta exige este formato exacto (dos espacios antes de PRIMARY KEY, etc.).
		dbDelta(
			"CREATE TABLE {$services} (
  id bigint(20) unsigned NOT NULL AUTO_INCREMENT,
  name varchar(120) NOT NULL,
  duration_minutes smallint(5) unsigned NOT NULL DEFAULT 30,
  price decimal(10,2) NOT NULL DEFAULT 0.00,
  deposit decimal(10,2) NOT NULL DEFAULT 0.00,
  active tinyint(1) NOT NULL DEFAULT 1,
  created_at datetime NOT NULL,
  PRIMARY KEY  (id)
) {$charset};"
		);

		dbDelta(
			"CREATE TABLE {$bookings} (
  id bigint(20) unsigned NOT NULL AUTO_INCREMENT,
  token char(32) NOT NULL,
  service_id bigint(20) unsigned NOT NULL,
  customer_name varchar(120) NOT NULL,
  customer_phone varchar(20) NOT NULL DEFAULT '',
  customer_email varchar(190) NOT NULL DEFAULT '',
  start_utc datetime NOT NULL,
  end_utc datetime NOT NULL,
  status varchar(20) NOT NULL,
  deposit decimal(10,2) NOT NULL,
  payment_method varchar(10) NOT NULL,
  charge_id varchar(64) NOT NULL DEFAULT '',
  qr_string text NULL,
  hold_expires_utc datetime NOT NULL,
  status_note varchar(255) NOT NULL DEFAULT '',
  charge_version int(10) unsigned NOT NULL DEFAULT 0,
  created_at datetime NOT NULL,
  updated_at datetime NOT NULL,
  PRIMARY KEY  (id),
  UNIQUE KEY token (token),
  KEY charge_id (charge_id),
  KEY slot (start_utc,end_utc,status),
  KEY status_hold (status,hold_expires_utc)
) {$charset};"
		);

		update_option( 'citas_anticipo_schema', self::SCHEMA_VERSION, false );
	}
}
