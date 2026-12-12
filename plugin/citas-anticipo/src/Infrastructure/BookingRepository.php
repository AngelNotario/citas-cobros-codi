<?php
/**
 * Citas guardadas en la base de datos de WordPress.
 *
 * @package CitasAnticipo
 */

declare(strict_types=1);

namespace CitasAnticipo\Infrastructure;

use CitasAnticipo\Domain\BookingStatus;
use DateTimeImmutable;
use DateTimeZone;

defined( 'ABSPATH' ) || exit;

final class BookingRepository {

	private function table(): string {
		global $wpdb;
		return $wpdb->prefix . 'ca_bookings';
	}

	/**
	 * Intervalos que ocupan horario entre dos instantes (citas confirmadas, en revisión
	 * y apartados que aún no vencen).
	 *
	 * @return array<int, array{0:DateTimeImmutable,1:DateTimeImmutable}>
	 */
	public function busy_between( DateTimeImmutable $from, DateTimeImmutable $to, DateTimeImmutable $now ): array {
		global $wpdb;
		$utc = new DateTimeZone( 'UTC' );
		// phpcs:disable WordPress.DB.PreparedSQL.InterpolatedNotPrepared
		$rows = $wpdb->get_results(
			$wpdb->prepare(
				"SELECT start_utc, end_utc FROM {$this->table()}
				 WHERE start_utc < %s AND end_utc > %s
				   AND ( status IN (%s, %s) OR ( status = %s AND hold_expires_utc > %s ) )",
				$to->setTimezone( $utc )->format( 'Y-m-d H:i:s' ),
				$from->setTimezone( $utc )->format( 'Y-m-d H:i:s' ),
				BookingStatus::CONFIRMED,
				BookingStatus::NEEDS_REVIEW,
				BookingStatus::HOLD,
				$now->setTimezone( $utc )->format( 'Y-m-d H:i:s' )
			),
			ARRAY_A
		);
		// phpcs:enable
		$busy = array();
		foreach ( (array) $rows as $row ) {
			$busy[] = array(
				new DateTimeImmutable( $row['start_utc'], $utc ),
				new DateTimeImmutable( $row['end_utc'], $utc ),
			);
		}
		return $busy;
	}

	/** @param array<string,mixed> $data */
	public function insert( array $data ): int {
		global $wpdb;
		$now                = current_time( 'mysql', true );
		$data['created_at'] = $now;
		$data['updated_at'] = $now;
		$wpdb->insert( $this->table(), $data );
		return (int) $wpdb->insert_id;
	}

	/** @param array<string,mixed> $fields */
	public function update( int $id, array $fields ): void {
		global $wpdb;
		$fields['updated_at'] = current_time( 'mysql', true );
		$wpdb->update( $this->table(), $fields, array( 'id' => $id ) );
	}

	/** @return array<string,mixed>|null */
	public function find_by_token( string $token ): ?array {
		global $wpdb;
		// phpcs:ignore WordPress.DB.PreparedSQL.InterpolatedNotPrepared
		$row = $wpdb->get_row( $wpdb->prepare( "SELECT * FROM {$this->table()} WHERE token = %s", $token ), ARRAY_A );
		return $row ? $row : null;
	}

	/** @return array<string,mixed>|null */
	public function find_by_charge( string $charge_id ): ?array {
		global $wpdb;
		// phpcs:ignore WordPress.DB.PreparedSQL.InterpolatedNotPrepared
		$row = $wpdb->get_row( $wpdb->prepare( "SELECT * FROM {$this->table()} WHERE charge_id = %s", $charge_id ), ARRAY_A );
		return $row ? $row : null;
	}

	/** @return array<int, array<string,mixed>> Apartados vencidos o por revisar con el motor. */
	public function holds_to_sync( DateTimeImmutable $now, int $limit = 50 ): array {
		global $wpdb;
		// phpcs:ignore WordPress.DB.PreparedSQL.InterpolatedNotPrepared
		$rows = $wpdb->get_results(
			$wpdb->prepare(
				"SELECT * FROM {$this->table()} WHERE status = %s AND hold_expires_utc <= %s ORDER BY hold_expires_utc ASC LIMIT %d", // phpcs:ignore WordPress.DB.PreparedSQL.InterpolatedNotPrepared
				BookingStatus::HOLD,
				$now->setTimezone( new DateTimeZone( 'UTC' ) )->format( 'Y-m-d H:i:s' ),
				$limit
			),
			ARRAY_A
		);
		return $rows ? $rows : array();
	}

	/**
	 * Listado para el panel.
	 *
	 * @return array<int, array<string,mixed>>
	 */
	public function latest( ?string $status = null, int $limit = 100 ): array {
		global $wpdb;
		$services = $wpdb->prefix . 'ca_services';
		$where    = $status ? $wpdb->prepare( 'WHERE b.status = %s', $status ) : '';
		// phpcs:ignore WordPress.DB.PreparedSQL.InterpolatedNotPrepared
		$rows = $wpdb->get_results(
			$wpdb->prepare(
				"SELECT b.*, s.name AS service_name FROM {$this->table()} b LEFT JOIN {$services} s ON s.id = b.service_id {$where} ORDER BY b.start_utc DESC LIMIT %d", // phpcs:ignore WordPress.DB.PreparedSQL.InterpolatedNotPrepared
				$limit
			),
			ARRAY_A
		);
		return $rows ? $rows : array();
	}

	/**
	 * Ejecuta $fn con un candado de MySQL para que dos clientes no aparten el mismo horario.
	 *
	 * @template T
	 * @param callable():T $fn
	 * @return T
	 */
	public function with_slot_lock( callable $fn ) {
		global $wpdb;
		$name = 'citas_anticipo_' . get_current_blog_id();
		$got  = (int) $wpdb->get_var( $wpdb->prepare( 'SELECT GET_LOCK(%s, 10)', $name ) );
		if ( 1 !== $got ) {
			throw new \RuntimeException( __( 'El sistema está ocupado, intenta de nuevo.', 'citas-anticipo' ) );
		}
		try {
			return $fn();
		} finally {
			$wpdb->query( $wpdb->prepare( 'SELECT RELEASE_LOCK(%s)', $name ) );
		}
	}
}
