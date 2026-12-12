<?php
/**
 * Casos de uso de la agenda: apartar, cobrar, confirmar y vencer citas.
 *
 * @package CitasAnticipo
 */

declare(strict_types=1);

namespace CitasAnticipo\Application;

use CitasAnticipo\Domain\Availability;
use CitasAnticipo\Domain\BookingStatus;
use CitasAnticipo\Infrastructure\BookingRepository;
use CitasAnticipo\Infrastructure\EngineClient;
use CitasAnticipo\Infrastructure\EngineError;
use CitasAnticipo\Infrastructure\ServiceRepository;
use CitasAnticipo\Settings;
use DateTimeImmutable;
use DateTimeZone;

defined( 'ABSPATH' ) || exit;

final class BookingService {

	public function __construct(
		private BookingRepository $bookings,
		private ServiceRepository $services,
		private EngineClient $engine,
	) {}

	public static function make(): self {
		return new self( new BookingRepository(), new ServiceRepository(), EngineClient::from_settings() );
	}

	public function availability(): Availability {
		$s = Settings::all();
		return new Availability( (array) $s['weekly_hours'], (int) $s['step_minutes'], wp_timezone(), (int) $s['min_notice_minutes'] );
	}

	/** @return string[] Inicios libres en ISO 8601 con zona del negocio. */
	public function slots( int $service_id, string $date ): array {
		$service = $this->require_service( $service_id );
		$tz      = wp_timezone();
		$day     = new DateTimeImmutable( $date . ' 00:00:00', $tz );
		$this->assert_within_window( $day );
		$now  = new DateTimeImmutable( 'now', $tz );
		$busy = $this->bookings->busy_between( $day, $day->modify( '+1 day' ), $now );
		return array_map(
			static fn ( DateTimeImmutable $d ) => $d->format( DATE_ATOM ),
			$this->availability()->free_slots( $date, $service['duration_minutes'], $busy, $now )
		);
	}

	/**
	 * Aparta el horario y genera el cobro del anticipo.
	 *
	 * @param array<string,string> $input service_id, start, name, phone, email, method.
	 * @return array<string,mixed> Vista pública de la cita.
	 * @throws BookingError Con un mensaje apto para mostrar al cliente.
	 */
	public function book( array $input ): array {
		$service = $this->require_service( (int) ( $input['service_id'] ?? 0 ) );
		$method  = strtoupper( (string) ( $input['method'] ?? '' ) );
		if ( ! in_array( $method, (array) Settings::get( 'methods' ), true ) ) {
			throw new BookingError( __( 'Método de pago no disponible.', 'citas-anticipo' ) );
		}
		$name = trim( sanitize_text_field( (string) ( $input['name'] ?? '' ) ) );
		if ( mb_strlen( $name ) < 2 ) {
			throw new BookingError( __( 'Escribe tu nombre.', 'citas-anticipo' ) );
		}
		$phone = preg_replace( '/\D+/', '', (string) ( $input['phone'] ?? '' ) );
		$phone = ( strlen( $phone ) === 12 && str_starts_with( $phone, '52' ) ) ? substr( $phone, 2 ) : $phone;
		if ( 10 !== strlen( $phone ) ) {
			throw new BookingError( __( 'El celular debe tener 10 dígitos.', 'citas-anticipo' ) );
		}
		$email = sanitize_email( (string) ( $input['email'] ?? '' ) );

		try {
			$start = new DateTimeImmutable( (string) ( $input['start'] ?? '' ) );
		} catch ( \Exception $e ) {
			throw new BookingError( __( 'Horario inválido.', 'citas-anticipo' ) );
		}
		$this->assert_within_window( $start );
		$end          = $start->modify( '+' . $service['duration_minutes'] . ' minutes' );
		$hold_minutes = (int) Settings::get( 'hold_minutes' );
		$utc          = new DateTimeZone( 'UTC' );
		$token        = bin2hex( random_bytes( 16 ) );

		// 1) Apartar el horario dentro de un candado (rápido, sin llamadas externas).
		$booking_id = $this->bookings->with_slot_lock(
			function () use ( $service, $start, $end, $utc, $token, $name, $phone, $email, $method, $hold_minutes ): int {
				$now  = new DateTimeImmutable( 'now', $utc );
				$busy = $this->bookings->busy_between( $start, $end, $now );
				if ( ! $this->availability()->is_bookable( $start, $service['duration_minutes'], $busy, $now ) ) {
					throw new BookingError( __( 'Ese horario ya no está disponible. Elige otro.', 'citas-anticipo' ) );
				}
				return $this->bookings->insert(
					array(
						'token'            => $token,
						'service_id'       => $service['id'],
						'customer_name'    => $name,
						'customer_phone'   => $phone,
						'customer_email'   => $email,
						'start_utc'        => $start->setTimezone( $utc )->format( 'Y-m-d H:i:s' ),
						'end_utc'          => $end->setTimezone( $utc )->format( 'Y-m-d H:i:s' ),
						'status'           => BookingStatus::HOLD,
						'deposit'          => $service['deposit'],
						'payment_method'   => $method,
						// Margen de 1 minuto sobre el cobro para no liberar antes de que el motor venza.
						'hold_expires_utc' => $now->modify( '+' . ( $hold_minutes + 1 ) . ' minutes' )->format( 'Y-m-d H:i:s' ),
					)
				);
			}
		);

		// 2) Pedir el cobro al motor (fuera del candado).
		$payload = array(
			'bookingRef'       => $token,
			'amount'           => $service['deposit'],
			'method'           => $method,
			'concept'          => mb_substr( sprintf( 'Anticipo %s', $service['name'] ), 0, 40 ),
			'expiresInSeconds' => $hold_minutes * 60,
		);
		if ( 'PUSH' === $method ) {
			$payload['phone'] = $phone;
		}
		try {
			$charge = $this->engine->create_charge( $payload, $token );
		} catch ( EngineError $e ) {
			$this->bookings->update(
				$booking_id,
				array(
					'status'      => BookingStatus::CANCELED,
					'status_note' => mb_substr( $e->getMessage(), 0, 255 ),
				)
			);
			do_action( 'citas_anticipo_charge_failed', $booking_id, $e );
			throw new BookingError( __( 'No pudimos generar el cobro del anticipo. Intenta de nuevo en unos minutos.', 'citas-anticipo' ), $e->type );
		}

		$this->bookings->update(
			$booking_id,
			array(
				'charge_id' => (string) ( $charge['id'] ?? '' ),
				'qr_string' => $charge['qr_string'] ?? null,
			)
		);
		return $this->public_view( (array) $this->bookings->find_by_token( $token ) );
	}

	/** Consulta el estado (y lo actualiza con el motor si sigue apartada). */
	public function status( string $token ): ?array {
		$booking = $this->bookings->find_by_token( $token );
		if ( ! $booking ) {
			return null;
		}
		if ( BookingStatus::HOLD === $booking['status'] && '' !== $booking['charge_id'] ) {
			$booking = $this->refresh( $booking );
		}
		return $this->public_view( $booking );
	}

	/**
	 * Aplica un aviso firmado del motor.
	 *
	 * @param array<string,mixed> $payload Cuerpo del aviso.
	 */
	public function apply_callback( array $payload ): bool {
		$charge  = is_array( $payload['charge'] ?? null ) ? $payload['charge'] : array();
		$booking = $this->bookings->find_by_charge( (string) ( $charge['id'] ?? '' ) );
		if ( ! $booking ) {
			return false;
		}
		$this->apply_charge_status( $booking, (string) ( $charge['status'] ?? '' ), (string) ( $charge['reviewReason'] ?? '' ), (int) ( $charge['version'] ?? 0 ) );
		return true;
	}

	/** Tarea programada: revisa con el motor los apartados que ya debieron vencer. */
	public function sync_expired_holds(): int {
		$count = 0;
		foreach ( $this->bookings->holds_to_sync( new DateTimeImmutable( 'now' ) ) as $booking ) {
			if ( '' === $booking['charge_id'] ) {
				$this->bookings->update( (int) $booking['id'], array( 'status' => BookingStatus::CANCELED, 'status_note' => 'Sin cobro asociado.' ) );
			} else {
				$this->refresh( $booking );
			}
			++$count;
		}
		return $count;
	}

	/** @param array<string,mixed> $booking */
	private function refresh( array $booking ): array {
		try {
			$charge = $this->engine->get_charge( (string) $booking['charge_id'] );
		} catch ( EngineError $e ) {
			return $booking; // se reintenta en la siguiente consulta o en la tarea programada
		}
		return $this->apply_charge_status( $booking, (string) ( $charge['status'] ?? '' ), (string) ( $charge['review_reason'] ?? '' ), null );
	}

	/** @param array<string,mixed> $booking */
	private function apply_charge_status( array $booking, string $charge_status, string $note, ?int $version ): array {
		$target = BookingStatus::from_charge_status( $charge_status );
		if ( null === $target || ! BookingStatus::can_transition( (string) $booking['status'], $target ) ) {
			return $booking;
		}
		if ( null !== $version && $version <= (int) $booking['charge_version'] ) {
			return $booking; // aviso viejo que llegó tarde
		}
		$fields = array( 'status' => $target );
		if ( '' !== $note ) {
			$fields['status_note'] = mb_substr( $note, 0, 255 );
		}
		if ( null !== $version ) {
			$fields['charge_version'] = $version;
		}
		$this->bookings->update( (int) $booking['id'], $fields );
		do_action( 'citas_anticipo_booking_status_changed', (int) $booking['id'], (string) $booking['status'], $target );
		return array_merge( $booking, $fields );
	}

	/** @param array<string,mixed> $booking */
	public function public_view( array $booking ): array {
		$tz      = wp_timezone();
		$utc     = new DateTimeZone( 'UTC' );
		$service = $this->services->find( (int) $booking['service_id'] );
		$hold    = new DateTimeImmutable( (string) $booking['hold_expires_utc'], $utc );
		return array(
			'token'        => $booking['token'],
			'status'       => $booking['status'],
			'status_label' => BookingStatus::label( (string) $booking['status'] ),
			'service'      => $service ? $service['name'] : '',
			'start'        => ( new DateTimeImmutable( (string) $booking['start_utc'], $utc ) )->setTimezone( $tz )->format( DATE_ATOM ),
			'deposit'      => $booking['deposit'],
			'method'       => $booking['payment_method'],
			'qr_string'    => BookingStatus::HOLD === $booking['status'] ? $booking['qr_string'] : null,
			'pay_before'   => $hold->modify( '-1 minute' )->setTimezone( $tz )->format( DATE_ATOM ),
			'phone_masked' => '******' . substr( (string) $booking['customer_phone'], -4 ),
		);
	}

	/** @return array<string,mixed> */
	private function require_service( int $id ): array {
		$service = $this->services->find( $id );
		if ( ! $service || ! $service['active'] ) {
			throw new BookingError( __( 'Servicio no disponible.', 'citas-anticipo' ) );
		}
		if ( (float) $service['deposit'] < 0.01 ) {
			throw new BookingError( __( 'Este servicio no tiene anticipo configurado.', 'citas-anticipo' ) );
		}
		return $service;
	}

	private function assert_within_window( DateTimeImmutable $moment ): void {
		$tz    = wp_timezone();
		$today = new DateTimeImmutable( 'today', $tz );
		$last  = $today->modify( '+' . (int) Settings::get( 'days_ahead' ) . ' days' );
		if ( $moment < $today || $moment > $last ) {
			throw new BookingError( __( 'Fecha fuera del rango permitido.', 'citas-anticipo' ) );
		}
	}
}
