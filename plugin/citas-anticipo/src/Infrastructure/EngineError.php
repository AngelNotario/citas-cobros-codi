<?php
/**
 * Error devuelto por el motor de cobros.
 *
 * @package CitasAnticipo
 */

declare(strict_types=1);

namespace CitasAnticipo\Infrastructure;

final class EngineError extends \RuntimeException {

	public function __construct(
		string $message,
		public readonly int $http_status,
		public readonly string $type,
		public readonly bool $retryable,
	) {
		parent::__construct( $message );
	}
}
