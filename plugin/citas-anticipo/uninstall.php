<?php
/**
 * Se ejecuta al borrar el plugin desde WordPress.
 * Por seguridad NO borra las citas ni los servicios a menos que se defina
 * CITAS_ANTICIPO_DELETE_DATA en wp-config.php.
 *
 * @package CitasAnticipo
 */

defined( 'WP_UNINSTALL_PLUGIN' ) || exit;

delete_option( 'citas_anticipo_settings' );
wp_clear_scheduled_hook( 'citas_anticipo_sync_holds' );

if ( defined( 'CITAS_ANTICIPO_DELETE_DATA' ) && CITAS_ANTICIPO_DELETE_DATA ) {
	global $wpdb;
	$wpdb->query( "DROP TABLE IF EXISTS {$wpdb->prefix}ca_bookings" ); // phpcs:ignore WordPress.DB.DirectDatabaseQuery
	$wpdb->query( "DROP TABLE IF EXISTS {$wpdb->prefix}ca_services" ); // phpcs:ignore WordPress.DB.DirectDatabaseQuery
	delete_option( 'citas_anticipo_schema' );
}
