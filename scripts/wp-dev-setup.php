<?php
/**
 * Configura el WordPress local de desarrollo. Se ejecuta con WP-CLI:
 *   $env:CA_ENGINE="https://…/dev/"; $env:CA_SITE_SECRET="…"
 *   php wp-cli.phar eval-file scripts/wp-dev-setup.php --path=C:\xampp\htdocs\citasdemo
 * Lee el secreto de una variable de entorno para que no quede en el historial.
 */

use CitasAnticipo\Infrastructure\ServiceRepository;
use CitasAnticipo\Settings;

$settings                = Settings::all();
$settings['engine_url']  = (string) getenv( 'CA_ENGINE' );
$settings['tenant_id']   = 'tn_demo';
$settings['site_secret'] = (string) getenv( 'CA_SITE_SECRET' );
update_option( Settings::OPTION, $settings, false );
WP_CLI::log( 'Plugin configurado: ' . ( Settings::is_configured() ? 'sí' : 'NO' ) );

$repo = new ServiceRepository();
if ( ! $repo->all( false ) ) {
	$repo->save( array( 'name' => 'Corte de cabello', 'duration_minutes' => 45, 'price' => '250.00', 'deposit' => '50.00', 'active' => true ) );
	$repo->save( array( 'name' => 'Prueba de pago CoDi', 'duration_minutes' => 30, 'price' => '1.00', 'deposit' => '0.01', 'active' => true ) );
}
foreach ( $repo->all() as $service ) {
	WP_CLI::log( sprintf( '#%d %s — anticipo $%s', $service['id'], $service['name'], $service['deposit'] ) );
}
