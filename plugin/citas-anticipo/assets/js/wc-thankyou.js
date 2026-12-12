/* global CitasCodiOrder, qrcode */
/**
 * Página de gracias de WooCommerce: muestra el QR o el aviso de la solicitud y
 * se actualiza sola cuando el pago se confirma.
 */
(function () {
	'use strict';

	const cfg = window.CitasCodiOrder;
	if (!cfg) { return; }
	const POLL_MS = 3000;

	document.addEventListener('DOMContentLoaded', () => {
		const root = document.querySelector('[data-citas-codi-order]');
		if (!root) { return; }
		const $ = (sel) => root.querySelector(sel);
		let pollTimer = null;
		let tickTimer = null;

		async function fetchStatus() {
			const url = `${cfg.api}/orders/${encodeURIComponent(cfg.orderId)}/status?key=${encodeURIComponent(cfg.orderKey)}`;
			const res = await fetch(url, { credentials: 'same-origin', headers: { 'X-WP-Nonce': cfg.restNonce } });
			if (!res.ok) { throw new Error('status'); }
			return res.json();
		}

		function render(view) {
			if (view.status === 'PENDING') {
				$('[data-pay]').hidden = false;
				$('[data-result]').hidden = true;
				if (view.method === 'QR' && view.qr_string && !$('[data-qr]').dataset.ready) {
					const qr = qrcode(0, 'M');
					qr.addData(view.qr_string);
					qr.make();
					$('[data-qr]').innerHTML = qr.createSvgTag({ cellSize: 5, margin: 2, scalable: true });
					$('[data-qr]').dataset.ready = '1';
					$('[data-qr]').hidden = false;
				}
				if (view.method === 'PUSH') {
					$('[data-push]').textContent = `Te enviamos una solicitud de pago al celular ${view.phone_masked}. Ábrela en la app de tu banco y apruébala.`;
					$('[data-push]').hidden = false;
				}
				if (view.method === 'LINK' && !view.test_mode && view.payment_url && /^https:\/\//.test(view.payment_url)) {
					$('[data-link-button]').href = view.payment_url;
					$('[data-link]').hidden = false;
				}
				startTimer(new Date(view.pay_before));
				return;
			}
			clearInterval(pollTimer);
			clearInterval(tickTimer);
			$('[data-pay]').hidden = true;
			const result = $('[data-result]');
			const messages = {
				PAID: ['citas-ok', '¡Pago recibido! Tu pedido ya está en proceso.'],
				EXPIRED: ['citas-warn', 'El tiempo para pagar terminó y el pedido se canceló. No se realizó ningún cobro.'],
				CANCELED: ['citas-warn', 'El cobro se canceló. No se realizó ningún cobro.'],
				NEEDS_REVIEW: ['citas-warn', 'Recibimos tu pago y la tienda lo está revisando. Te contactarán pronto.'],
			};
			const [cls, text] = messages[view.status] || ['citas-warn', view.status];
			result.className = `citas-codi-result ${cls}`;
			result.textContent = text;
			result.hidden = false;
		}

		function startTimer(deadline) {
			if (tickTimer) { return; }
			const out = $('[data-timer]');
			const tick = () => {
				const left = Math.max(0, Math.floor((deadline - Date.now()) / 1000));
				out.textContent = `${String(Math.floor(left / 60)).padStart(2, '0')}:${String(left % 60).padStart(2, '0')}`;
			};
			tick();
			tickTimer = setInterval(tick, 1000);
		}

		async function poll() {
			try { render(await fetchStatus()); } catch (e) { /* se reintenta */ }
		}

		render(cfg.initial);
		if (cfg.initial.status === 'PENDING') { pollTimer = setInterval(poll, POLL_MS); }
	});
}());
