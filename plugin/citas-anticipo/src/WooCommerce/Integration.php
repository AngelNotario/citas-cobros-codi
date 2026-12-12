<?php
/**
 * Integración con WooCommerce. Solo se activa si WooCommerce está presente.
 *
 * @package CitasAnticipo
 */

declare(strict_types=1);

namespace CitasAnticipo\WooCommerce;

use CitasAnticipo\Http\RestController;
use CitasAnticipo\Infrastructure\EngineError;
use WC_Order;
use WP_Error;
use WP_REST_Request;
use WP_REST_Response;

defined( 'ABSPATH' ) || exit;

final class Integration {

	public const SIMULATE_ACTION = 'citas_codi_simulate';

	/** Declara compatibilidad con pedidos HPOS y pago con bloques (debe engancharse muy temprano). */
	public static function declare_compatibility(): void {
		add_action(
			'before_woocommerce_init',
			static function (): void {
				if ( class_exists( \Automattic\WooCommerce\Utilities\FeaturesUtil::class ) ) {
					\Automattic\WooCommerce\Utilities\FeaturesUtil::declare_compatibility( 'custom_order_tables', CITAS_ANTICIPO_FILE, true );
					\Automattic\WooCommerce\Utilities\FeaturesUtil::declare_compatibility( 'cart_checkout_blocks', CITAS_ANTICIPO_FILE, true );
				}
			}
		);
	}

	public function register(): void {
		if ( ! class_exists( 'WooCommerce' ) ) {
			return;
		}
		add_filter( 'woocommerce_payment_gateways', array( $this, 'add_gateway' ) );
		add_action( 'woocommerce_blocks_payment_method_type_registration', array( $this, 'register_blocks' ) );
		add_action( 'init', array( $this, 'register_assets' ) );
		add_action( 'woocommerce_thankyou_' . CodiGateway::ID, array( $this, 'thankyou' ) );
		add_action( 'rest_api_init', array( $this, 'register_routes' ) );
		add_filter( 'woocommerce_order_actions', array( $this, 'order_actions' ), 10, 2 );
		add_action( 'woocommerce_order_action_' . self::SIMULATE_ACTION, array( $this, 'simulate_from_admin' ) );
		add_action( 'woocommerce_admin_order_data_after_billing_address', array( $this, 'admin_details' ) );
	}

	/** @param string[] $gateways */
	public function add_gateway( array $gateways ): array {
		$gateways[] = CodiGateway::class;
		return $gateways;
	}

	public function register_blocks( $registry ): void {
		$registry->register( new BlocksSupport() );
	}

	public function register_assets(): void {
		// Igual que el formulario de citas: se registra en 'init' para que funcione con temas de bloques.
		wp_register_script( 'citas-anticipo-qr', CITAS_ANTICIPO_URL . 'assets/vendor/qrcode.js', array(), '1.4.4', true );
		wp_register_script( 'citas-anticipo-wc-thankyou', CITAS_ANTICIPO_URL . 'assets/js/wc-thankyou.js', array( 'citas-anticipo-qr' ), citas_anticipo_asset_version( 'assets/js/wc-thankyou.js' ), true );
		wp_register_style( 'citas-anticipo', CITAS_ANTICIPO_URL . 'assets/css/booking.css', array(), citas_anticipo_asset_version( 'assets/css/booking.css' ) );
	}

	/** Página de gracias: QR o aviso de solicitud, contador y actualización automática. */
	public function thankyou( $order_id ): void {
		$order = wc_get_order( $order_id );
		if ( ! $order instanceof WC_Order || '' === (string) $order->get_meta( OrderPayments::META_CHARGE ) ) {
			return;
		}
		$view = OrderPayments::make()->refresh( $order );
		wp_enqueue_style( 'citas-anticipo' );
		wp_enqueue_script( 'citas-anticipo-wc-thankyou' );
		wp_add_inline_script(
			'citas-anticipo-wc-thankyou',
			'window.CitasCodiOrder = ' . wp_json_encode(
				array(
					'api'       => esc_url_raw( rest_url( RestController::NAMESPACE ) ),
					'restNonce' => wp_create_nonce( 'wp_rest' ),
					'orderId'   => $order->get_id(),
					'orderKey'  => $order->get_order_key(),
					'initial'   => $view,
				)
			) . ';',
			'before'
		);
		?>
		<section class="ca-booking citas-codi-order" data-citas-codi-order>
			<div data-pay>
				<h2><?php esc_html_e( 'Paga tu pedido con CoDi', 'citas-anticipo' ); ?></h2>
				<?php if ( $view['test_mode'] ) : ?>
					<p class="ca-alert"><?php esc_html_e( 'Modo prueba: este QR no se puede pagar. Usa "Simular pago" desde el pedido en el panel.', 'citas-anticipo' ); ?></p>
				<?php endif; ?>
				<p class="ca-summary">
					<?php
					printf(
						/* translators: 1: número de pedido, 2: total */
						esc_html__( 'Pedido #%1$s · Total %2$s', 'citas-anticipo' ),
						esc_html( (string) $view['order'] ),
						wp_kses_post( wc_price( (float) $view['total'] ) )
					);
					?>
				</p>
				<div class="ca-qr" data-qr hidden aria-label="<?php esc_attr_e( 'Código QR de pago CoDi', 'citas-anticipo' ); ?>"></div>
				<p class="ca-push" data-push hidden></p>
				<p class="citas-codi-link" data-link hidden><a class="ca-button" data-link-button rel="noopener"><?php esc_html_e( 'Link de pago (CoDi y otras formas de pago)', 'citas-anticipo' ); ?></a></p>
				<p class="ca-timer"><?php esc_html_e( 'Tiempo para pagar:', 'citas-anticipo' ); ?> <strong data-timer>--:--</strong></p>
				<p class="ca-muted"><?php esc_html_e( 'Cuando pagues, esta página se actualiza sola.', 'citas-anticipo' ); ?></p>
			</div>
			<p class="citas-codi-result" data-result hidden role="status"></p>
		</section>
		<?php
	}

	public function register_routes(): void {
		register_rest_route(
			RestController::NAMESPACE,
			'/orders/(?P<id>\d+)/status',
			array(
				'methods'             => 'GET',
				'callback'            => array( $this, 'order_status' ),
				'permission_callback' => '__return_true', // se autoriza con la llave del pedido
				'args'                => array(
					'key' => array( 'required' => true, 'type' => 'string' ),
				),
			)
		);
	}

	public function order_status( WP_REST_Request $request ): WP_REST_Response|WP_Error {
		$order = wc_get_order( (int) $request['id'] );
		// La llave del pedido (wc_order_…) es secreta y solo la conoce quien hizo la compra.
		if ( ! $order instanceof WC_Order || ! hash_equals( $order->get_order_key(), (string) $request['key'] ) ) {
			return new WP_Error( 'citas_not_found', __( 'Pedido no encontrado.', 'citas-anticipo' ), array( 'status' => 404 ) );
		}
		$response = new WP_REST_Response( OrderPayments::make()->refresh( $order ) );
		$response->header( 'Cache-Control', 'no-store' );
		return $response;
	}

	/** Botón "Simular pago CoDi" en el pedido (solo pedidos en modo prueba con cobro pendiente). */
	public function order_actions( array $actions, $order = null ): array {
		if ( $order instanceof WC_Order
			&& 'no' === $order->get_meta( OrderPayments::META_LIVEMODE )
			&& in_array( $order->get_meta( OrderPayments::META_STATUS ), array( 'PENDING', 'PAID' ), true ) ) {
			$actions[ self::SIMULATE_ACTION ] = __( 'Simular pago CoDi (modo prueba)', 'citas-anticipo' );
		}
		return $actions;
	}

	public function simulate_from_admin( WC_Order $order ): void {
		try {
			OrderPayments::make()->simulate( $order );
		} catch ( EngineError $e ) {
			$order->add_order_note( sprintf( /* translators: %s: error */ __( 'No se pudo simular el pago: %s', 'citas-anticipo' ), $e->getMessage() ) );
		}
	}

	/** Datos del cobro CoDi dentro del pedido en el panel. */
	public function admin_details( WC_Order $order ): void {
		$charge = (string) $order->get_meta( OrderPayments::META_CHARGE );
		if ( '' === $charge ) {
			return;
		}
		$rows = array(
			__( 'Folio CoDi', 'citas-anticipo' )       => $charge,
			__( 'Estado del cobro', 'citas-anticipo' ) => (string) $order->get_meta( OrderPayments::META_STATUS ),
			__( 'Clave de rastreo', 'citas-anticipo' ) => (string) $order->get_meta( OrderPayments::META_TRACKING ),
			__( 'Modo', 'citas-anticipo' )             => 'no' === $order->get_meta( OrderPayments::META_LIVEMODE ) ? __( 'Prueba', 'citas-anticipo' ) : __( 'Real', 'citas-anticipo' ),
		);
		echo '<div class="citas-codi-admin"><h3>' . esc_html__( 'Pago CoDi', 'citas-anticipo' ) . '</h3>';
		foreach ( $rows as $label => $value ) {
			printf( '<p><strong>%s:</strong> %s</p>', esc_html( $label ), esc_html( '' !== $value ? $value : '—' ) );
		}
		echo '</div>';
	}
}
