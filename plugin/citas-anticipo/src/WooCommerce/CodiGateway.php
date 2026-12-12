<?php
/**
 * Forma de pago "CoDi" para WooCommerce.
 *
 * El cliente elige QR o solicitud a su app bancaria; al confirmar el pedido se
 * genera el cobro y la página de gracias muestra el QR (o el aviso de la
 * solicitud) y se actualiza sola cuando el pago se confirma.
 *
 * @package CitasAnticipo
 */

declare(strict_types=1);

namespace CitasAnticipo\WooCommerce;

use CitasAnticipo\Infrastructure\EngineError;
use CitasAnticipo\Settings;
use WC_Order;
use WC_Payment_Gateway;

defined( 'ABSPATH' ) || exit;

final class CodiGateway extends WC_Payment_Gateway {

	public const ID = 'citas_codi';

	public function __construct() {
		$this->id                 = self::ID;
		$this->method_title       = __( 'CoDi (pey)', 'citas-anticipo' );
		$this->method_description = __( 'Cobros CoDi sin comisión: el cliente paga con QR o aprueba una solicitud en la app de su banco. El pedido se marca como pagado solo.', 'citas-anticipo' );
		$this->has_fields         = true;
		$this->supports           = array( 'products' );

		$this->init_form_fields();
		$this->init_settings();
		$this->title       = (string) $this->get_option( 'title' );
		$this->description = (string) $this->get_option( 'description' );

		add_action( 'woocommerce_update_options_payment_gateways_' . $this->id, array( $this, 'process_admin_options' ) );
	}

	public function init_form_fields(): void {
		$this->form_fields = array(
			'enabled'         => array(
				'title'   => __( 'Activar', 'citas-anticipo' ),
				'type'    => 'checkbox',
				'label'   => __( 'Aceptar pagos con CoDi', 'citas-anticipo' ),
				'default' => 'no',
			),
			'title'           => array(
				'title'   => __( 'Nombre que ve el cliente', 'citas-anticipo' ),
				'type'    => 'text',
				'default' => __( 'CoDi — paga desde la app de tu banco', 'citas-anticipo' ),
			),
			'description'     => array(
				'title'   => __( 'Descripción', 'citas-anticipo' ),
				'type'    => 'textarea',
				'default' => __( 'Sin comisiones. Escanea un QR o aprueba la solicitud que llega a tu app bancaria.', 'citas-anticipo' ),
			),
			'methods'         => array(
				'title'   => __( 'Formas de pago CoDi', 'citas-anticipo' ),
				'type'    => 'multiselect',
				'class'   => 'wc-enhanced-select',
				'options' => array(
					'QR'   => __( 'Código QR', 'citas-anticipo' ),
					'PUSH' => __( 'Solicitud a la app del banco (celular)', 'citas-anticipo' ),
					'LINK' => __( 'Link de pago (CoDi y otras formas de pago)', 'citas-anticipo' ),
				),
				'default' => array( 'QR', 'PUSH' ),
			),
			'expires_minutes' => array(
				'title'             => __( 'Tiempo para pagar (minutos)', 'citas-anticipo' ),
				'type'              => 'number',
				'default'           => 30,
				'custom_attributes' => array( 'min' => 6, 'max' => 1440 ),
				'description'       => __( 'Mínimo 6 minutos (límite de CoDi). Si no pagan a tiempo, el pedido se cancela.', 'citas-anticipo' ),
			),
			'test_mode'       => array(
				'title'       => __( 'Modo prueba', 'citas-anticipo' ),
				'type'        => 'checkbox',
				'label'       => __( 'No mover dinero: generar cobros de prueba y permitir "Simular pago" desde el pedido', 'citas-anticipo' ),
				'default'     => 'no',
				'description' => __( 'Úsalo para probar tu tienda. Los QR de prueba no se pueden pagar.', 'citas-anticipo' ),
			),
		);
	}

	public function is_available(): bool {
		return parent::is_available()
			&& Settings::is_configured()
			&& 'MXN' === get_woocommerce_currency();
	}

	/** @return string[] */
	public function enabled_methods(): array {
		$allowed = array( 'QR', 'PUSH' );
		// El motor exige HTTPS para las URLs de regreso del link: sin HTTPS no se ofrece.
		if ( self::site_is_https() ) {
			$allowed[] = 'LINK';
		}
		$methods = array_values( array_intersect( $allowed, (array) $this->get_option( 'methods', array( 'QR' ) ) ) );
		return $methods ? $methods : array( 'QR' );
	}

	public static function site_is_https(): bool {
		return str_starts_with( home_url(), 'https://' );
	}

	public static function method_label( string $method ): string {
		switch ( $method ) {
			case 'PUSH':
				return __( 'Solicitud a la app de mi banco', 'citas-anticipo' );
			case 'LINK':
				return __( 'Link de pago (CoDi y otras formas de pago)', 'citas-anticipo' );
			default:
				return __( 'Código QR', 'citas-anticipo' );
		}
	}

	public function is_test_mode(): bool {
		return 'yes' === $this->get_option( 'test_mode' );
	}

	/** Campos del pago clásico (la versión con bloques está en BlocksSupport). */
	public function payment_fields(): void {
		if ( $this->description ) {
			echo wp_kses_post( wpautop( $this->description ) );
		}
		$methods = $this->enabled_methods();
		echo '<fieldset class="citas-codi-fields">';
		foreach ( $methods as $i => $method ) {
			printf(
				'<p><label><input type="radio" name="citas_codi_method" value="%1$s" %2$s> %3$s</label></p>',
				esc_attr( $method ),
				checked( 0, $i, false ),
				esc_html( self::method_label( $method ) )
			);
		}
		if ( in_array( 'PUSH', $methods, true ) ) {
			printf(
				'<p><label>%s<br><input type="tel" name="citas_codi_phone" inputmode="numeric" autocomplete="tel-national" placeholder="10 dígitos"></label></p>',
				esc_html__( 'Celular registrado en tu banco (solo para la solicitud)', 'citas-anticipo' )
			);
		}
		echo '</fieldset>';
	}

	public function validate_fields(): bool {
		[ $method, $phone ] = $this->read_choice( null );
		if ( 'PUSH' === $method && 10 !== strlen( $phone ) ) {
			wc_add_notice( __( 'Escribe el celular de 10 dígitos registrado en tu banco.', 'citas-anticipo' ), 'error' );
			return false;
		}
		return true;
	}

	/**
	 * @param int $order_id Pedido.
	 * @return array<string,string>
	 */
	public function process_payment( $order_id ): array {
		$order = wc_get_order( $order_id );
		if ( ! $order instanceof WC_Order ) {
			return array( 'result' => 'failure' );
		}
		[ $method, $phone ] = $this->read_choice( $order );
		if ( 'PUSH' === $method && 10 !== strlen( $phone ) ) {
			wc_add_notice( __( 'Escribe el celular de 10 dígitos registrado en tu banco.', 'citas-anticipo' ), 'error' );
			return array( 'result' => 'failure' );
		}
		try {
			OrderPayments::make()->create_charge( $order, $method, $phone, (int) $this->get_option( 'expires_minutes', 30 ), ! $this->is_test_mode() );
		} catch ( EngineError $e ) {
			$order->add_order_note( sprintf( /* translators: %s: error */ __( 'No se pudo generar el cobro CoDi: %s', 'citas-anticipo' ), $e->getMessage() ) );
			wc_add_notice( __( 'No pudimos generar el cobro CoDi. Intenta de nuevo en unos minutos o elige otra forma de pago.', 'citas-anticipo' ), 'error' );
			return array( 'result' => 'failure' );
		}
		$order->update_status( 'pending', __( 'Esperando el pago CoDi.', 'citas-anticipo' ) );
		if ( WC()->cart ) { // no existe fuera del navegador (p. ej. pedidos creados desde el panel o la terminal)
			WC()->cart->empty_cart();
		}
		return array(
			'result'   => 'success',
			'redirect' => $this->get_return_url( $order ),
		);
	}

	/**
	 * Método y celular elegidos. Los datos llegan por $_POST tanto en el pago clásico
	 * como en el de bloques (WooCommerce copia paymentMethodData a $_POST para pasarelas clásicas).
	 *
	 * @return array{0:string,1:string}
	 */
	private function read_choice( ?WC_Order $order ): array {
		// phpcs:disable WordPress.Security.NonceVerification.Missing -- WooCommerce ya verificó el nonce del pago.
		$method = sanitize_text_field( wp_unslash( (string) ( $_POST['citas_codi_method'] ?? '' ) ) );
		$phone  = sanitize_text_field( wp_unslash( (string) ( $_POST['citas_codi_phone'] ?? '' ) ) );
		// phpcs:enable
		$billing_phone = $order ? (string) $order->get_billing_phone() : '';
		return PaymentRules::normalize_choice( $this->enabled_methods(), $method, $phone, $billing_phone );
	}
}
