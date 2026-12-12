<?php
/**
 * Cálculo de horarios libres. Código puro (sin WordPress) para poder probarlo.
 *
 * @package CitasAnticipo
 */

declare(strict_types=1);

namespace CitasAnticipo\Domain;

use DateInterval;
use DateTimeImmutable;
use DateTimeZone;

final class Availability {

	/**
	 * @param array<int, array{0:string,1:string}|null> $weekly_hours Horario por día ISO (1=lunes … 7=domingo), p. ej. [1 => ['09:00','18:00'], 7 => null].
	 * @param int                                       $step_minutes Cada cuántos minutos empieza un horario.
	 * @param int                                       $min_notice_minutes Anticipación mínima para reservar.
	 */
	public function __construct(
		private array $weekly_hours,
		private int $step_minutes,
		private DateTimeZone $timezone,
		private int $min_notice_minutes = 60,
	) {
		if ( $this->step_minutes < 5 ) {
			throw new \InvalidArgumentException( 'El intervalo mínimo es de 5 minutos.' );
		}
	}

	/**
	 * Horarios libres de un día.
	 *
	 * @param string                                                 $date             Fecha local Y-m-d.
	 * @param int                                                    $duration_minutes Duración del servicio.
	 * @param array<int, array{0:DateTimeImmutable,1:DateTimeImmutable}> $busy        Intervalos ocupados (cualquier zona).
	 * @return DateTimeImmutable[] Inicios disponibles, en la zona del negocio.
	 */
	public function free_slots( string $date, int $duration_minutes, array $busy, DateTimeImmutable $now ): array {
		$day = DateTimeImmutable::createFromFormat( '!Y-m-d', $date, $this->timezone );
		if ( false === $day || $day->format( 'Y-m-d' ) !== $date ) {
			throw new \InvalidArgumentException( 'Fecha inválida.' );
		}
		$hours = $this->weekly_hours[ (int) $day->format( 'N' ) ] ?? null;
		if ( ! $hours ) {
			return array();
		}

		$open     = $this->at( $day, $hours[0] );
		$close    = $this->at( $day, $hours[1] );
		$duration = new DateInterval( 'PT' . $duration_minutes . 'M' );
		$step     = new DateInterval( 'PT' . $this->step_minutes . 'M' );
		$earliest = $now->setTimezone( $this->timezone )->add( new DateInterval( 'PT' . $this->min_notice_minutes . 'M' ) );

		$slots = array();
		for ( $start = $open; $start->add( $duration ) <= $close; $start = $start->add( $step ) ) {
			$end = $start->add( $duration );
			if ( $start < $earliest ) {
				continue;
			}
			if ( $this->overlaps_any( $start, $end, $busy ) ) {
				continue;
			}
			$slots[] = $start;
		}
		return $slots;
	}

	/** ¿Este inicio es un horario válido y libre? (se vuelve a revisar al reservar). */
	public function is_bookable( DateTimeImmutable $start, int $duration_minutes, array $busy, DateTimeImmutable $now ): bool {
		$local = $start->setTimezone( $this->timezone );
		foreach ( $this->free_slots( $local->format( 'Y-m-d' ), $duration_minutes, $busy, $now ) as $slot ) {
			if ( $slot == $local ) { // phpcs:ignore Universal.Operators.StrictComparisons -- comparar instantes, no objetos.
				return true;
			}
		}
		return false;
	}

	private function at( DateTimeImmutable $day, string $hh_mm ): DateTimeImmutable {
		if ( ! preg_match( '/^([01]\d|2[0-3]):([0-5]\d)$/', $hh_mm, $m ) ) {
			throw new \InvalidArgumentException( "Hora inválida: {$hh_mm}" );
		}
		return $day->setTime( (int) $m[1], (int) $m[2] );
	}

	private function overlaps_any( DateTimeImmutable $start, DateTimeImmutable $end, array $busy ): bool {
		foreach ( $busy as [ $b_start, $b_end ] ) {
			if ( $start < $b_end && $b_start < $end ) {
				return true;
			}
		}
		return false;
	}
}
