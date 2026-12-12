<?php
/**
 * Servicios que ofrece el negocio (corte, consulta, etc.).
 *
 * @package CitasAnticipo
 */

declare(strict_types=1);

namespace CitasAnticipo\Infrastructure;

defined( 'ABSPATH' ) || exit;

final class ServiceRepository {

	private function table(): string {
		global $wpdb;
		return $wpdb->prefix . 'ca_services';
	}

	/** @return array<int, array<string,mixed>> */
	public function all( bool $only_active = true ): array {
		global $wpdb;
		$where = $only_active ? 'WHERE active = 1' : '';
		// phpcs:ignore WordPress.DB.PreparedSQL.InterpolatedNotPrepared -- nombre de tabla y cláusula fija.
		$rows = $wpdb->get_results( "SELECT * FROM {$this->table()} {$where} ORDER BY name ASC", ARRAY_A );
		return array_map( array( $this, 'cast' ), $rows ? $rows : array() );
	}

	/** @return array<string,mixed>|null */
	public function find( int $id ): ?array {
		global $wpdb;
		// phpcs:ignore WordPress.DB.PreparedSQL.InterpolatedNotPrepared
		$row = $wpdb->get_row( $wpdb->prepare( "SELECT * FROM {$this->table()} WHERE id = %d", $id ), ARRAY_A );
		return $row ? $this->cast( $row ) : null;
	}

	/** @param array<string,mixed> $data */
	public function save( array $data, ?int $id = null ): int {
		global $wpdb;
		$row = array(
			'name'             => $data['name'],
			'duration_minutes' => $data['duration_minutes'],
			'price'            => $data['price'],
			'deposit'          => $data['deposit'],
			'active'           => $data['active'] ? 1 : 0,
		);
		if ( $id ) {
			$wpdb->update( $this->table(), $row, array( 'id' => $id ) );
			return $id;
		}
		$row['created_at'] = current_time( 'mysql', true );
		$wpdb->insert( $this->table(), $row );
		return (int) $wpdb->insert_id;
	}

	/** @param array<string,mixed> $row */
	private function cast( array $row ): array {
		return array(
			'id'               => (int) $row['id'],
			'name'             => (string) $row['name'],
			'duration_minutes' => (int) $row['duration_minutes'],
			'price'            => (string) $row['price'],
			'deposit'          => (string) $row['deposit'],
			'active'           => (bool) $row['active'],
		);
	}
}
