<?php
declare(strict_types=1);

namespace CitasAnticipo\Tests;

use CitasAnticipo\Domain\BookingStatus as S;
use PHPUnit\Framework\TestCase;

final class BookingStatusTest extends TestCase {

	public function test_traduce_estados_del_cobro(): void {
		$this->assertSame( S::CONFIRMED, S::from_charge_status( 'PAID' ) );
		$this->assertSame( S::HOLD, S::from_charge_status( 'PENDING' ) );
		$this->assertNull( S::from_charge_status( 'ALGO' ) );
	}

	public function test_apartada_puede_pasar_a_cualquier_final(): void {
		foreach ( array( S::CONFIRMED, S::EXPIRED, S::CANCELED, S::NEEDS_REVIEW ) as $to ) {
			$this->assertTrue( S::can_transition( S::HOLD, $to ), $to );
		}
	}

	public function test_confirmada_no_regresa_ni_vence(): void {
		$this->assertFalse( S::can_transition( S::CONFIRMED, S::HOLD ) );
		$this->assertFalse( S::can_transition( S::CONFIRMED, S::EXPIRED ) );
		$this->assertTrue( S::can_transition( S::CONFIRMED, S::NEEDS_REVIEW ) );
	}

	public function test_vencida_solo_pasa_a_revision_por_pago_tardio(): void {
		$this->assertFalse( S::can_transition( S::EXPIRED, S::CONFIRMED ) );
		$this->assertTrue( S::can_transition( S::EXPIRED, S::NEEDS_REVIEW ) );
	}

	public function test_mismo_estado_no_es_transicion(): void {
		$this->assertFalse( S::can_transition( S::HOLD, S::HOLD ) );
	}
}
