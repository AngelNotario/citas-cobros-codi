<?php
/**
 * Pagos CoDi de pedidos de WooCommerce: crear el cobro, consultar su estado y
 * reflejarlo en el pedido. Toda la información del cobro vive en metadatos del
 * pedido (compatible con HPOS: se usa la API de WC_Order, nunca post meta directo).
 *
 * @package CitasAnticipo
 */

declare(strict_types=1);

namespace CitasAnticipo\WooCommerce;

use CitasAnticipo\Infrastructure\EngineClient;
use CitasAnticipo\Infrastructure\EngineError;
use WC_Order;

defined( 'ABSPATH' ) || exit;

final class OrderPayments {

	public const META_CHARGE   = '_citas_charge_id';
	public const META_STATUS   = '_citas_charge_status';
	public const META_METHOD   = '_citas_method';
	public const META_QR       = '_citas_qr';
	public const META_EXPIRES  = '_citas_expires_at';
	public const META_LIVEMODE = '_citas_livemode';
	public const META_TRACKING = '_citas_tracking_key';
	public const META_VERSION  = '_citas_charge_version';
	public const META_PHONE    = '_citas_phone_masked';
	public const META_PAY_URL  = '_citas_payment_url';

	public function __construct( private EngineClient $engine ) {}

	public static function make(): self {
		return new self( EngineClient::from_settings() );
	}

	/**
	 * Crea el cobro CoDi del pedido. Idempotente: si el pedido ya tiene cobro pendiente, lo reutiliza.
	 *
	 * @throws EngineError Si el motor o pey rechazan el cobro.
	 */
	public function create_charge( WC_Order $order, string $method, string $phone, int $expires_minutes, bool $livemode ): void {
		if ( $order->get_meta( self::META_CHARGE ) && 'PENDING' === $order->get_meta( self::META_STATUS ) ) {
			return;
		}
		$attempt = (int) $order->get_meta( '_citas_attempt' ) + 1;
		$payload = array(
			'bookingRef'       => 'wc-' . $order->get_id(),
			'amount'           => wc_format_decimal( $order->get_total(), 2 ),
			'method'           => $method,
			// Concepto corto (límite de 40 de CoDi) con el número de pedido para identificarlo en el banco.
			'concept'          => mb_substr( sprintf( 'Pedido %s %s', $order->get_order_number(), get_bloginfo( 'name' ) ), 0, 40 ),
			'expiresInSeconds' => max( 6, $expires_minutes ) * 60,
			'mode'             => $livemode ? 'live' : 'test',
		);
		if ( 'PUSH' === $method ) {
			$payload['phone'] = $phone;
		}
		if ( 'LINK' === $method ) {
			$urls                  = self::link_urls( $order );
			$payload['successUrl'] = $urls['success'];
			$payload['backUrl']    = $urls['back'];
		}
		// La llave incluye el intento: si el cliente reintenta tras un vencimiento, es un cobro nuevo.
		$charge = $this->engine->create_charge( $payload, $order->get_order_key() . '-' . $attempt );

		$order->update_meta_data( '_citas_attempt', $attempt );
		$order->update_meta_data( self::META_CHARGE, (string) $charge['id'] );
		$order->update_meta_data( self::META_STATUS, (string) $charge['status'] );
		$order->update_meta_data( self::META_METHOD, $method );
		$order->update_meta_data( self::META_QR, (string) ( $charge['qr_string'] ?? '' ) );
		$order->update_meta_data( self::META_PAY_URL, (string) ( $charge['payment_url'] ?? '' ) );
		$order->update_meta_data( self::META_EXPIRES, (string) $charge['expires_at'] );
		$order->update_meta_data( self::META_LIVEMODE, $livemode ? 'yes' : 'no' );
		$order->update_meta_data( self::META_PHONE, '' !== $phone ? '******' . substr( $phone, -4 ) : '' );
		$order->set_transaction_id( (string) $charge['id'] );
		$order->add_order_note(
			sprintf(
				/* translators: 1: método, 2: id del cobro */
				__( 'Cobro CoDi generado (%1$s). Folio: %2$s.', 'citas-anticipo' ),
				self::method_note( $method ),
				$charge['id']
			) . ( $livemode ? '' : ' ' . __( '[MODO PRUEBA]', 'citas-anticipo' ) )
		);
		$order->save();
	}

	/**
	 * URLs a donde pey regresa al cliente al terminar el link. El motor exige HTTPS.
	 *
	 * @return array{success:string,back:string}
	 */
	public static function link_urls( WC_Order $order ): array {
		$urls = array(
			'success' => $order->get_checkout_order_received_url(),
			'back'    => wc_get_checkout_url(),
		);
		/**
		 * Permite cambiar las URLs del link de pago (por ejemplo, en pruebas locales con HTTPS).
		 *
		 * @param array{success:string,back:string} $urls  URLs por omisión.
		 * @param WC_Order                          $order Pedido.
		 */
		return (array) apply_filters( 'citas_anticipo_link_urls', $urls, $order );
	}

	public static function method_note( string $method ): string {
		switch ( $method ) {
			case 'PUSH':
				return __( 'solicitud al celular', 'citas-anticipo' );
			case 'LINK':
				return __( 'link de pago', 'citas-anticipo' );
			default:
				return 'QR';
		}
	}

	/** Consulta el motor y actualiza el pedido. Devuelve la vista pública del pago. */
	public function refresh( WC_Order $order ): array {
		$charge_id = (string) $order->get_meta( self::META_CHARGE );
		if ( '' !== $charge_id && 'PENDING' === $order->get_meta( self::META_STATUS ) ) {
			try {
				$this->apply( $order, $this->engine->get_charge( $charge_id ), null );
			} catch ( EngineError $e ) {
				// Se reintenta en la siguiente consulta; el estado guardado sigue siendo válido.
				unset( $e );
			}
		}
		return $this->public_view( $order );
	}

	/** Simula el pago de un pedido en modo prueba (botón del panel). */
	public function simulate( WC_Order $order, ?string $amount = null ): void {
		if ( 'no' !== $order->get_meta( self::META_LIVEMODE ) ) {
			throw new EngineError( __( 'Solo se puede simular el pago de pedidos en modo prueba.', 'citas-anticipo' ), 409, 'NOT_IN_TEST_MODE', false );
		}
		$charge = $this->engine->simulate_payment( (string) $order->get_meta( self::META_CHARGE ), $amount );
		$this->apply( $order, $charge, null );
	}

	/**
	 * Refleja el estado del cobro en el pedido.
	 *
	 * @param array<string,mixed> $charge  Cobro como lo devuelve el motor (o el aviso).
	 * @param int|null            $version Versión del aviso (para descartar avisos viejos).
	 */
	public function apply( WC_Order $order, array $charge, ?int $version ): void {
		if ( null !== $version && $version <= (int) $order->get_meta( self::META_VERSION ) ) {
			return;
		}
		$status   = (string) ( $charge['status'] ?? '' );
		$previous = (string) $order->get_meta( self::META_STATUS );
		$tracking = (string) ( $charge['tracking_key'] ?? $charge['trackingKey'] ?? '' );
		if ( null !== $version ) {
			$order->update_meta_data( self::META_VERSION, $version );
		}
		if ( '' !== $tracking ) {
			$order->update_meta_data( self::META_TRACKING, $tracking );
		}
		if ( $status === $previous ) {
			$order->save();
			return;
		}
		$order->update_meta_data( self::META_STATUS, $status );

		switch ( $status ) {
			case 'PAID':
				$order->save();
				if ( ! $order->is_paid() ) {
					// payment_complete() pasa el pedido a "Procesando" (o "Completado" si es virtual) y descuenta inventario.
					$order->payment_complete( (string) $order->get_meta( self::META_CHARGE ) );
				}
				$order->add_order_note(
					sprintf(
						/* translators: %s: clave de rastreo */
						__( 'Pago CoDi confirmado por pey. Clave de rastreo: %s', 'citas-anticipo' ),
						'' !== $tracking ? $tracking : '—'
					)
				);
				break;
			case 'EXPIRED':
				$order->save();
				if ( ! $order->is_paid() ) {
					$order->update_status( (string) PaymentRules::order_status_for_charge( $status ), __( 'El tiempo para pagar con CoDi terminó.', 'citas-anticipo' ) );
				}
				break;
			case 'CANCELED':
				$order->save();
				if ( ! $order->is_paid() ) {
					$order->update_status( (string) PaymentRules::order_status_for_charge( $status ), __( 'El cobro CoDi se canceló.', 'citas-anticipo' ) );
				}
				break;
			case 'NEEDS_REVIEW':
				$order->save();
				$reason = (string) ( $charge['review_reason'] ?? $charge['reviewReason'] ?? '' );
				$total  = (string) ( $charge['total_received'] ?? $charge['totalReceived'] ?? '' );
				$order->update_status(
					(string) PaymentRules::order_status_for_charge( $status ),
					trim( __( 'Pago CoDi en revisión:', 'citas-anticipo' ) . ' ' . ( '' !== $reason ? $reason : sprintf( /* translators: %s total */ __( 'Total recibido: $%s.', 'citas-anticipo' ), $total ) ) )
				);
				break;
			default:
				$order->save();
		}
	}

	/** Lo que necesita la página de gracias (sin datos sensibles). */
	public function public_view( WC_Order $order ): array {
		$status = (string) $order->get_meta( self::META_STATUS );
		return array(
			'order'        => $order->get_order_number(),
			'status'       => '' === $status ? 'PENDING' : $status,
			'method'       => (string) $order->get_meta( self::META_METHOD ),
			'qr_string'    => 'PENDING' === $status ? (string) $order->get_meta( self::META_QR ) : null,
			'payment_url'  => 'PENDING' === $status ? (string) $order->get_meta( self::META_PAY_URL ) : null,
			'pay_before'   => (string) $order->get_meta( self::META_EXPIRES ),
			'total'        => wc_format_decimal( $order->get_total(), 2 ),
			'phone_masked' => (string) $order->get_meta( self::META_PHONE ),
			'test_mode'    => 'no' === $order->get_meta( self::META_LIVEMODE ),
		);
	}

	/** Tarea programada: pedidos con cobro pendiente que ya debieron vencer. */
	public function sync_overdue( int $limit = 25 ): int {
		$orders = wc_get_orders(
			array(
				'limit'          => $limit,
				'status'         => array( 'pending', 'on-hold' ),
				'payment_method' => CodiGateway::ID,
				'meta_query'     => array( // phpcs:ignore WordPress.DB.SlowDBQuery
					array(
						'key'   => self::META_STATUS,
						'value' => 'PENDING',
					),
				),
			)
		);
		$count = 0;
		foreach ( $orders as $order ) {
			$expires = strtotime( (string) $order->get_meta( self::META_EXPIRES ) );
			if ( $expires && $expires <= time() ) {
				$this->refresh( $order );
				++$count;
			}
		}
		return $count;
	}

	/** Busca el pedido de un cobro (para los avisos del motor). */
	public static function find_order_by_charge( string $charge_id ): ?WC_Order {
		if ( '' === $charge_id || ! function_exists( 'wc_get_orders' ) ) {
			return null;
		}
		$orders = wc_get_orders(
			array(
				'limit'      => 1,
				'meta_query' => array( // phpcs:ignore WordPress.DB.SlowDBQuery
					array(
						'key'   => self::META_CHARGE,
						'value' => $charge_id,
					),
				),
			)
		);
		return $orders ? $orders[0] : null;
	}
}
