<?php
/**
 * Registro de la forma de pago CoDi en el pago con bloques de WooCommerce.
 *
 * @package CitasAnticipo
 */

declare(strict_types=1);

namespace CitasAnticipo\WooCommerce;

use Automattic\WooCommerce\Blocks\Payments\Integrations\AbstractPaymentMethodType;

defined( 'ABSPATH' ) || exit;

final class BlocksSupport extends AbstractPaymentMethodType {

	protected $name = CodiGateway::ID;

	private ?CodiGateway $gateway = null;

	public function initialize(): void {
		$gateways      = WC()->payment_gateways()->payment_gateways();
		$this->gateway = $gateways[ CodiGateway::ID ] ?? null;
	}

	public function is_active(): bool {
		return $this->gateway instanceof CodiGateway && $this->gateway->is_available();
	}

	/** @return string[] */
	public function get_payment_method_script_handles(): array {
		wp_register_script(
			'citas-anticipo-wc-blocks',
			CITAS_ANTICIPO_URL . 'assets/js/wc-blocks.js',
			array( 'wc-blocks-registry', 'wc-settings', 'wp-element', 'wp-html-entities' ),
			citas_anticipo_asset_version( 'assets/js/wc-blocks.js' ),
			true
		);
		return array( 'citas-anticipo-wc-blocks' );
	}

	/** @return array<string,mixed> */
	public function get_payment_method_data(): array {
		if ( ! $this->gateway ) {
			return array();
		}
		return array(
			'title'       => $this->gateway->title,
			'description' => $this->gateway->description,
			'methods'     => $this->gateway->enabled_methods(),
			'testMode'    => $this->gateway->is_test_mode(),
			'supports'    => $this->gateway->supports,
		);
	}
}
