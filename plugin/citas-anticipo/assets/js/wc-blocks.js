/**
 * Forma de pago CoDi para el pago con bloques de WooCommerce (sin paso de compilación).
 */
(function () {
	'use strict';

	const registry = window.wc && window.wc.wcBlocksRegistry;
	const wcSettings = window.wc && window.wc.wcSettings;
	if (!registry || !wcSettings || !window.wp || !window.wp.element) { return; }

	const { createElement: h, useState, useEffect } = window.wp.element;
	const decode = (window.wp.htmlEntities && window.wp.htmlEntities.decodeEntities) || ((s) => s);
	const settings = wcSettings.getSetting('citas_codi_data', {});
	const methods = settings.methods && settings.methods.length ? settings.methods : ['QR'];
	const title = decode(settings.title || 'CoDi');

	const LABELS = {
		QR: 'Código QR',
		PUSH: 'Solicitud a la app de mi banco',
		LINK: 'Link de pago (CoDi y otras formas de pago)',
	};

	function Content(props) {
		const { eventRegistration, emitResponse } = props;
		const [method, setMethod] = useState(methods[0]);
		const [phone, setPhone] = useState('');

		useEffect(() => {
			return eventRegistration.onPaymentSetup(() => {
				const digits = phone.replace(/\D/g, '').replace(/^52(?=\d{10}$)/, '');
				if (method === 'PUSH' && digits.length !== 10) {
					return { type: emitResponse.responseTypes.ERROR, message: 'Escribe el celular de 10 dígitos registrado en tu banco.' };
				}
				return {
					type: emitResponse.responseTypes.SUCCESS,
					meta: { paymentMethodData: { citas_codi_method: method, citas_codi_phone: digits } },
				};
			});
		}, [eventRegistration, emitResponse, method, phone]);

		const children = [];
		if (settings.description) { children.push(h('p', { key: 'd' }, decode(settings.description))); }
		if (settings.testMode) {
			children.push(h('p', { key: 't', style: { fontWeight: 600 } }, 'Modo prueba: no se moverá dinero.'));
		}
		if (methods.length > 1) {
			children.push(h('div', { key: 'm', role: 'radiogroup', 'aria-label': 'Cómo quieres pagar' },
				methods.map((m) => h('label', { key: m, style: { display: 'block', margin: '6px 0' } },
					h('input', { type: 'radio', name: 'citas_codi_method', value: m, checked: method === m, onChange: () => setMethod(m) }),
					' ', LABELS[m] || m))));
		}
		if (method === 'PUSH') {
			children.push(h('label', { key: 'p', style: { display: 'block', marginTop: '8px' } },
				'Celular registrado en tu banco',
				h('input', {
					type: 'tel', inputMode: 'numeric', autoComplete: 'tel-national', placeholder: '10 dígitos',
					value: phone, onChange: (e) => setPhone(e.target.value), style: { display: 'block', width: '100%', marginTop: '4px' },
				})));
		}
		return h('div', { className: 'citas-codi-block' }, children);
	}

	registry.registerPaymentMethod({
		name: 'citas_codi',
		label: h('span', null, title),
		ariaLabel: title,
		content: h(Content),
		edit: h(Content),
		canMakePayment: () => true,
		supports: { features: settings.supports || ['products'] },
	});
}());
