<?php
declare(strict_types=1);

namespace CitasAnticipo\Tests;

use CitasAnticipo\Domain\Availability;
use DateTimeImmutable;
use DateTimeZone;
use PHPUnit\Framework\TestCase;

final class AvailabilityTest extends TestCase {

	private DateTimeZone $tz;

	protected function setUp(): void {
		$this->tz = new DateTimeZone( 'America/Mexico_City' );
	}

	private function availability( int $step = 30, int $notice = 60 ): Availability {
		return new Availability(
			array( 1 => array( '09:00', '12:00' ), 2 => array( '09:00', '12:00' ), 7 => null ),
			$step,
			$this->tz,
			$notice
		);
	}

	private function at( string $local ): DateTimeImmutable {
		return new DateTimeImmutable( $local, $this->tz );
	}

	private function times( array $slots ): array {
		return array_map( static fn ( DateTimeImmutable $d ) => $d->format( 'H:i' ), $slots );
	}

	public function test_dia_completo_sin_citas(): void {
		// Lunes 14 dic 2026; "ahora" es el domingo anterior.
		$slots = $this->availability()->free_slots( '2026-12-14', 60, array(), $this->at( '2026-12-13 10:00' ) );
		$this->assertSame( array( '09:00', '09:30', '10:00', '10:30', '11:00' ), $this->times( $slots ) );
	}

	public function test_dia_cerrado(): void {
		$this->assertSame( array(), $this->availability()->free_slots( '2026-12-13', 30, array(), $this->at( '2026-12-12 10:00' ) ) );
	}

	public function test_respeta_citas_ocupadas_en_otra_zona_horaria(): void {
		// Cita de 10:00 a 11:00 hora de CDMX expresada en UTC (16:00–17:00).
		$utc  = new DateTimeZone( 'UTC' );
		$busy = array( array( new DateTimeImmutable( '2026-12-14 16:00', $utc ), new DateTimeImmutable( '2026-12-14 17:00', $utc ) ) );
		$slots = $this->availability()->free_slots( '2026-12-14', 60, $busy, $this->at( '2026-12-13 10:00' ) );
		$this->assertSame( array( '09:00', '11:00' ), $this->times( $slots ) );
	}

	public function test_anticipacion_minima(): void {
		$slots = $this->availability()->free_slots( '2026-12-14', 30, array(), $this->at( '2026-12-14 09:40' ) );
		$this->assertSame( '11:00', $this->times( $slots )[0] );
	}

	public function test_el_servicio_debe_caber_antes_del_cierre(): void {
		$slots = $this->availability()->free_slots( '2026-12-14', 90, array(), $this->at( '2026-12-13 10:00' ) );
		$this->assertSame( '10:30', end( $slots )->format( 'H:i' ) );
	}

	public function test_is_bookable_valida_inicio_exacto(): void {
		$a   = $this->availability();
		$now = $this->at( '2026-12-13 10:00' );
		$this->assertTrue( $a->is_bookable( $this->at( '2026-12-14 09:30' ), 30, array(), $now ) );
		$this->assertFalse( $a->is_bookable( $this->at( '2026-12-14 09:45' ), 30, array(), $now ) );
		$this->assertFalse( $a->is_bookable( $this->at( '2026-12-14 12:00' ), 30, array(), $now ) );
	}

	public function test_fecha_invalida(): void {
		$this->expectException( \InvalidArgumentException::class );
		$this->availability()->free_slots( '2026-02-30', 30, array(), $this->at( '2026-01-01 00:00' ) );
	}
}
