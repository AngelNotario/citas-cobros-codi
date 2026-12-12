<?php
declare(strict_types=1);

namespace CitasAnticipo\Tests;

use CitasAnticipo\WooCommerce\PaymentRules as R;
use PHPUnit\Framework\TestCase;

final class PaymentRulesTest extends TestCase {

	public function test_estado_del_cobro_se_traduce_a_estado_del_pedido(): void {
		$this->assertSame( 'cancelled', R::order_status_for_charge( 'EXPIRED' ) );
		$this->assertSame( 'failed', R::order_status_for_charge( 'CANCELED' ) );
		$this->assertSame( 'on-hold', R::order_status_for_charge( 'NEEDS_REVIEW' ) );
		$this->assertNull( R::order_status_for_charge( 'PAID' ) );
		$this->assertNull( R::order_status_for_charge( 'PENDING' ) );
	}

	public function test_metodo_no_activo_cae_al_primero_activo(): void {
		[ $method ] = R::normalize_choice( array( 'QR', 'PUSH' ), 'LINK', '', '' );
		$this->assertSame( 'QR', $method );
	}

	public function test_metodo_se_acepta_sin_importar_mayusculas(): void {
		[ $method ] = R::normalize_choice( array( 'QR', 'PUSH' ), 'push', '5512345678', '' );
		$this->assertSame( 'PUSH', $method );
	}

	public function test_link_solo_si_esta_activo(): void {
		[ $method ] = R::normalize_choice( array( 'QR', 'PUSH' ), 'LINK', '', '' );
		$this->assertSame( 'QR', $method, 'sin HTTPS el link no se ofrece' );
		[ $method ] = R::normalize_choice( array( 'QR', 'LINK' ), 'LINK', '', '' );
		$this->assertSame( 'LINK', $method );
	}

	public function test_celular_con_prefijo_52_queda_en_10_digitos(): void {
		[ , $phone ] = R::normalize_choice( array( 'PUSH' ), 'PUSH', '+52 55 1234 5678', '' );
		$this->assertSame( '5512345678', $phone );
	}

	public function test_sin_celular_usa_el_del_pedido(): void {
		[ , $phone ] = R::normalize_choice( array( 'PUSH' ), 'PUSH', '', '(55) 1234-5678' );
		$this->assertSame( '5512345678', $phone );
	}

	public function test_celular_de_otra_longitud_se_devuelve_tal_cual_para_que_la_validacion_lo_rechace(): void {
		[ , $phone ] = R::normalize_choice( array( 'PUSH' ), 'PUSH', '12345', '' );
		$this->assertSame( '12345', $phone );
	}
}
