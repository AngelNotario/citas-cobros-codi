<?php
declare(strict_types=1);

namespace CitasAnticipo\Tests;

use CitasAnticipo\Infrastructure\Signer;
use PHPUnit\Framework\TestCase;

/**
 * Los vectores "del backend" se generaron con el código Python del motor de cobros:
 * si PHP y Python no coinciden byte a byte, el sitio y el motor no se entienden.
 */
final class SignerTest extends TestCase {

	private const SECRET = 'c2VjcmV0by1kZWwtc2l0aW8tZGUtMzItYnl0ZXMhISE=';
	private const TS     = 1765382400;

	public function test_firma_de_peticion_igual_que_el_backend_python(): void {
		$this->assertSame(
			'v1,/k7c3W1MNSryGHeuCAmL5xAyhAJfOhTwCnePpa0k5d8=',
			Signer::sign_request( self::SECRET, 'rq-1', self::TS, 'post', '/v1/charges', '{"amount":"150"}' )
		);
	}

	public function test_firma_de_aviso_igual_que_el_backend_python(): void {
		$this->assertSame(
			'v1,CSlAEVIYXvqSG7Nuqwfv64FGm1DZ2+NuZG0qDAVOxto=',
			Signer::sign_webhook( self::SECRET, 'ch_1.v2', self::TS, '{"type":"charge.updated"}' )
		);
	}

	public function test_vector_oficial_de_standard_webhooks(): void {
		$this->assertSame(
			'v1,g0hM9SsE+OTPJTGt/tmIKtSyZlE3uFJELVlNIOLJ1OE=',
			Signer::sign_webhook( 'whsec_MfKQ9r8GKYqrTwjUPD8ILPZIo2LaLaSw', 'msg_p5jXN8AQM9LWM0D4loKWxJek', 1614265330, '{"test": 2432232314}' )
		);
	}

	private function headers( string $sig, int $ts = self::TS, string $id = 'ch_1.v2' ): array {
		return array( 'Webhook-Id' => $id, 'Webhook-Timestamp' => (string) $ts, 'Webhook-Signature' => $sig );
	}

	public function test_verifica_aviso_valido(): void {
		$body = '{"type":"charge.updated"}';
		$sig  = Signer::sign_webhook( self::SECRET, 'ch_1.v2', self::TS, $body );
		$this->assertTrue( Signer::verify_webhook( $this->headers( $sig ), $body, self::SECRET, self::TS + 10 ) );
	}

	public function test_rechaza_cuerpo_alterado(): void {
		$sig = Signer::sign_webhook( self::SECRET, 'ch_1.v2', self::TS, '{"status":"PAID"}' );
		$this->assertFalse( Signer::verify_webhook( $this->headers( $sig ), '{"status":"EXPIRED"}', self::SECRET, self::TS ) );
	}

	public function test_rechaza_aviso_viejo(): void {
		$sig = Signer::sign_webhook( self::SECRET, 'ch_1.v2', self::TS, '{}' );
		$this->assertFalse( Signer::verify_webhook( $this->headers( $sig ), '{}', self::SECRET, self::TS + 301 ) );
	}

	public function test_rechaza_otro_secreto(): void {
		$other = base64_encode( str_repeat( 'x', 32 ) );
		$sig   = Signer::sign_webhook( $other, 'ch_1.v2', self::TS, '{}' );
		$this->assertFalse( Signer::verify_webhook( $this->headers( $sig ), '{}', self::SECRET, self::TS ) );
	}

	public function test_rechaza_encabezados_incompletos(): void {
		$this->assertFalse( Signer::verify_webhook( array(), '{}', self::SECRET, self::TS ) );
		$this->assertFalse( Signer::verify_webhook( $this->headers( 'v1,x', 0, '' ), '{}', self::SECRET, self::TS ) );
	}

	public function test_secreto_mal_formado_no_truena(): void {
		$this->assertFalse( Signer::verify_webhook( $this->headers( 'v1,x' ), '{}', '%%%', self::TS ) );
	}
}
