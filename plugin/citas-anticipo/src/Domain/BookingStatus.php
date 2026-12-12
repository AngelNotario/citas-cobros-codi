<?php
/**
 * Estados de una cita y su relación con el estado del cobro en el motor.
 *
 * @package CitasAnticipo
 */

declare(strict_types=1);

namespace CitasAnticipo\Domain;

final class BookingStatus {

	public const HOLD         = 'HOLD';          // horario apartado, esperando el anticipo
	public const CONFIRMED    = 'CONFIRMED';     // anticipo pagado
	public const EXPIRED      = 'EXPIRED';       // no se pagó a tiempo; horario liberado
	public const CANCELED     = 'CANCELED';      // cancelada o el cobro no se pudo generar
	public const NEEDS_REVIEW = 'NEEDS_REVIEW';  // llegó dinero en condiciones raras; revisar

	/** Estados que ocupan el horario. */
	public const BLOCKING = array( self::HOLD, self::CONFIRMED, self::NEEDS_REVIEW );

	private const FROM_CHARGE = array(
		'PENDING'      => self::HOLD,
		'PAID'         => self::CONFIRMED,
		'EXPIRED'      => self::EXPIRED,
		'CANCELED'     => self::CANCELED,
		'NEEDS_REVIEW' => self::NEEDS_REVIEW,
	);

	public static function from_charge_status( string $charge_status ): ?string {
		return self::FROM_CHARGE[ $charge_status ] ?? null;
	}

	/**
	 * Solo se avanza: una cita confirmada o en revisión no vuelve a "apartada"
	 * aunque llegue una respuesta vieja fuera de orden.
	 */
	public static function can_transition( string $from, string $to ): bool {
		if ( $from === $to ) {
			return false;
		}
		if ( self::HOLD === $from ) {
			return true;
		}
		if ( in_array( $from, array( self::EXPIRED, self::CANCELED ), true ) ) {
			// Pago tardío: el motor lo marca en revisión.
			return self::NEEDS_REVIEW === $to;
		}
		if ( self::CONFIRMED === $from ) {
			return self::NEEDS_REVIEW === $to; // p. ej. pago duplicado
		}
		return false;
	}

	public static function label( string $status ): string {
		$labels = array(
			self::HOLD         => __( 'Esperando anticipo', 'citas-anticipo' ),
			self::CONFIRMED    => __( 'Confirmada', 'citas-anticipo' ),
			self::EXPIRED      => __( 'Vencida', 'citas-anticipo' ),
			self::CANCELED     => __( 'Cancelada', 'citas-anticipo' ),
			self::NEEDS_REVIEW => __( 'Revisar pago', 'citas-anticipo' ),
		);
		return $labels[ $status ] ?? $status;
	}
}
