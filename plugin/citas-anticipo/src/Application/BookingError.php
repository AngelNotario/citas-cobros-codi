<?php
/**
 * Error de reserva con un mensaje apto para el cliente.
 *
 * @package CitasAnticipo
 */

declare(strict_types=1);

namespace CitasAnticipo\Application;

final class BookingError extends \RuntimeException {

	public function __construct( string $message, public readonly string $code_name = 'BOOKING_ERROR' ) {
		parent::__construct( $message );
	}
}
