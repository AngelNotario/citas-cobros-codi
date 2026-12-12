/* global CitasAnticipo, qrcode */
/**
 * Formulario de reserva con pago de anticipo por CoDi.
 * Sin dependencias salvo el generador de QR (qrcode-generator, MIT).
 */
(function () {
	'use strict';

	const cfg = window.CitasAnticipo;
	if (!cfg) {
		// Sin configuración no se puede reservar: se avisa en vez de quedarse "cargando".
		document.addEventListener('DOMContentLoaded', () => {
			document.querySelectorAll('[data-ca-root] [data-ca-services]').forEach((box) => {
				box.textContent = 'Las reservas no están disponibles en este momento.';
			});
		});
		return;
	}
	const STORAGE_KEY = 'citas_anticipo_token';
	const POLL_MS = 3000;

	function init(root) {
		const $ = (sel) => root.querySelector(sel);
		const labels = { loading: root.dataset.caLoading, empty: root.dataset.caEmpty, error: root.dataset.caUnavailable,
			name: root.dataset.caNameMessage, phone: root.dataset.caPhoneMessage, email: root.dataset.caEmailMessage };
		const state = { service: null, start: null, token: null, pollTimer: null, tickTimer: null, weekOffset: 0, weekRequest: 0 };
		const money = new Intl.NumberFormat(cfg.locale || 'es-MX', { style: 'currency', currency: 'MXN' });
		const fmtDate = new Intl.DateTimeFormat(cfg.locale || 'es-MX', {
			weekday: 'long', day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit', timeZone: cfg.timezone,
		});
		const fmtTime = new Intl.DateTimeFormat(cfg.locale || 'es-MX', { hour: '2-digit', minute: '2-digit', timeZone: cfg.timezone });

		function showStep(n) {
			root.querySelectorAll('[data-ca-step]').forEach((s) => { s.hidden = s.dataset.caStep !== String(n); });
			root.querySelectorAll('[data-ca-step-label]').forEach((l) => {
				l.classList.toggle('is-active', Number(l.dataset.caStepLabel) === n);
				l.classList.toggle('is-done', Number(l.dataset.caStepLabel) < n);
			});
			hideError();
		}
		function showError(msg) { const e = $('[data-ca-error]'); e.textContent = msg; e.hidden = false; }
		function hideError() { $('[data-ca-error]').hidden = true; }

		async function api(path, options = {}) {
			const res = await fetch(cfg.api + path, {
				credentials: 'same-origin',
				headers: { 'Content-Type': 'application/json', 'X-CA-Nonce': cfg.nonce, 'X-WP-Nonce': cfg.restNonce },
				...options,
			});
			const data = await res.json().catch(() => ({}));
			if (!res.ok) { throw new Error(data.message || 'Ocurrió un error. Intenta de nuevo.'); }
			return data;
		}

		function el(tag, attrs = {}, text = '') {
			const node = document.createElement(tag);
			Object.entries(attrs).forEach(([k, v]) => node.setAttribute(k, v));
			if (text) { node.textContent = text; }
			return node;
		}

		// ── Paso 1: servicios ──────────────────────────────────────────────
		async function loadServices() {
			const box = $('[data-ca-services]');
			try {
				const services = await api('/services');
				box.textContent = '';
				if (!services.length) { box.appendChild(el('p', { class: 'ca-muted' }, 'No hay servicios disponibles por ahora.')); return; }
				services.forEach((s) => {
					const btn = el('button', { type: 'button', class: 'ca-card' });
					btn.appendChild(el('strong', {}, s.name));
					btn.appendChild(el('span', {}, `${s.duration} min · ${money.format(Number(s.price))}`));
					btn.appendChild(el('small', {}, `Anticipo: ${money.format(Number(s.deposit))}`));
					btn.addEventListener('click', () => { state.service = s; openSlots(); });
					box.appendChild(btn);
				});
			} catch (err) { showError(err.message); }
		}

		// ── Paso 2: horarios ───────────────────────────────────────────────
		function localDate(offsetDays) {
			const parts = new Intl.DateTimeFormat('en-CA', { timeZone: cfg.timezone }).format(new Date(Date.now() + offsetDays * 864e5));
			return parts; // YYYY-MM-DD
		}
		function openSlots() {
			const input = $('[data-ca-date]');
			input.min = localDate(0);
			input.max = localDate(cfg.daysAhead);
			if (!input.value || input.value < input.min) { input.value = input.min; }
			showStep(2);
			state.weekOffset = 0;
			loadWeek();
			loadSlots();
		}
		function dateAt(offset) {
			const day = new Date(`${localDate(0)}T12:00:00Z`);
			day.setUTCDate(day.getUTCDate() + offset);
			return day.toISOString().slice(0, 10);
		}
		async function loadWeek() {
			const box = $('[data-ca-week]');
			const request = ++state.weekRequest;
			box.textContent = '';
			$('[data-ca-week-prev]').disabled = state.weekOffset === 0;
			$('[data-ca-week-next]').disabled = state.weekOffset + 7 > cfg.daysAhead;
			const formatter = new Intl.DateTimeFormat(cfg.locale || 'es-MX', { weekday: 'short', day: 'numeric', month: 'short', timeZone: 'UTC' });
			for (let i = 0; i < 7 && state.weekOffset + i <= cfg.daysAhead; i++) {
				const date = dateAt(state.weekOffset + i);
				const button = el('button', { type: 'button', class: 'ca-day', disabled: 'disabled' });
				button.appendChild(el('strong', {}, formatter.format(new Date(`${date}T12:00:00Z`))));
				const description = el('small', {}, labels.loading);
				button.appendChild(description);
				box.appendChild(button);
				api(`/slots?service_id=${state.service.id}&date=${date}`).then(({ slots }) => {
					if (request !== state.weekRequest) { return; }
					description.textContent = slots.length ? '' : labels.empty;
					button.disabled = !slots.length;
					button.classList.toggle('is-selected', date === $('[data-ca-date]').value);
					button.addEventListener('click', () => {
						$('[data-ca-date]').value = date;
						box.querySelectorAll('.ca-day').forEach((item) => item.classList.remove('is-selected'));
						button.classList.add('is-selected');
						loadSlots();
					});
				}).catch(() => { if (request === state.weekRequest) { description.textContent = labels.error; } });
			}
		}
		async function loadSlots() {
			const box = $('[data-ca-slots]');
			box.textContent = 'Buscando horarios…';
			try {
				const { slots } = await api(`/slots?service_id=${state.service.id}&date=${$('[data-ca-date]').value}`);
				box.textContent = '';
				if (!slots.length) { box.appendChild(el('p', { class: 'ca-muted' }, 'No hay horarios libres ese día. Prueba otro.')); return; }
				slots.forEach((iso) => {
					const btn = el('button', { type: 'button', class: 'ca-slot' }, fmtTime.format(new Date(iso)));
					btn.addEventListener('click', () => { state.start = iso; openForm(); });
					box.appendChild(btn);
				});
			} catch (err) { box.textContent = ''; showError(err.message); }
		}

		// ── Paso 3: datos y método de pago ─────────────────────────────────
		function openForm() {
			$('[data-ca-summary]').textContent =
				`${state.service.name} · ${fmtDate.format(new Date(state.start))} · Anticipo ${money.format(Number(state.service.deposit))}`;
			root.querySelectorAll('[data-ca-method]').forEach((label) => {
				const enabled = cfg.methods.includes(label.dataset.caMethod);
				label.hidden = !enabled;
				label.querySelector('input').disabled = !enabled;
			});
			const first = root.querySelector('[data-ca-method]:not([hidden]) input');
			if (first && !root.querySelector('input[name="method"]:checked')) { first.checked = true; }
			showStep(3);
		}
		async function submit(event) {
			event.preventDefault();
			const form = event.target;
			let firstInvalid = null;
			['name', 'phone', 'email'].forEach((name) => {
				const field = form.elements[name];
				const invalid = !field.checkValidity() || (name === 'name' && field.value.trim().length < 2);
				const message = root.querySelector(`[data-ca-field-error="${name}"]`);
				message.textContent = invalid ? labels[name] : '';
				message.hidden = !invalid;
				field.setAttribute('aria-invalid', String(invalid));
				if (invalid && !firstInvalid) { firstInvalid = field; }
			});
			if (firstInvalid) { firstInvalid.focus(); return; }
			const data = new FormData(form);
			const button = $('[data-ca-submit]');
			button.disabled = true;
			button.textContent = 'Generando cobro…';
			try {
				const booking = await api('/bookings', {
					method: 'POST',
					body: JSON.stringify({
						service_id: state.service.id, start: state.start, name: data.get('name'),
						phone: data.get('phone'), email: data.get('email'), method: data.get('method'),
					}),
				});
				remember(booking.token);
				showPayment(booking);
			} catch (err) {
				showError(err.message);
				if (/horario/i.test(err.message)) { openSlots(); }
			} finally {
				button.disabled = false;
				button.textContent = 'Apartar y pagar anticipo';
			}
		}

		// ── Paso 4: pago y espera de confirmación ──────────────────────────
		function showPayment(booking) {
			state.token = booking.token;
			showStep(4);
			$('[data-ca-pay]').hidden = false;
			$('[data-ca-result]').hidden = true;
			$('[data-ca-pay-summary]').textContent =
				`${booking.service} · ${fmtDate.format(new Date(booking.start))} · Anticipo ${money.format(Number(booking.deposit))}`;
			const qrBox = $('[data-ca-qr]');
			const push = $('[data-ca-push]');
			if (booking.method === 'QR' && booking.qr_string) {
				const qr = qrcode(0, 'M');
				qr.addData(booking.qr_string);
				qr.make();
				qrBox.innerHTML = qr.createSvgTag({ cellSize: 5, margin: 2, scalable: true });
				qrBox.setAttribute('aria-label', 'Código QR de pago CoDi');
				qrBox.hidden = false;
				push.hidden = true;
			} else {
				push.textContent = `Te enviamos una solicitud de pago al celular ${booking.phone_masked}. Ábrela en la app de tu banco y apruébala.`;
				push.hidden = false;
				qrBox.hidden = true;
			}
			startTimer(new Date(booking.pay_before));
			startPolling();
			handleStatus(booking);
		}
		function startTimer(deadline) {
			clearInterval(state.tickTimer);
			const out = $('[data-ca-timer]');
			const tick = () => {
				const left = Math.max(0, Math.floor((deadline - Date.now()) / 1000));
				out.textContent = `${String(Math.floor(left / 60)).padStart(2, '0')}:${String(left % 60).padStart(2, '0')}`;
			};
			tick();
			state.tickTimer = setInterval(tick, 1000);
		}
		function startPolling() {
			clearInterval(state.pollTimer);
			state.pollTimer = setInterval(async () => {
				try { handleStatus(await api(`/bookings/${state.token}`)); } catch (e) { /* se reintenta */ }
			}, POLL_MS);
		}
		function stopTimers() { clearInterval(state.pollTimer); clearInterval(state.tickTimer); }

		function handleStatus(booking) {
			if (booking.status === 'HOLD') { return; }
			stopTimers();
			forget();
			const result = $('[data-ca-result]');
			result.textContent = '';
			$('[data-ca-pay]').hidden = true;
			result.hidden = false;
			const messages = {
				CONFIRMED: ['ca-ok', '¡Listo! Tu cita está confirmada.', `${booking.service} · ${fmtDate.format(new Date(booking.start))}. Te esperamos.`],
				EXPIRED: ['ca-warn', 'El tiempo para pagar terminó.', 'Liberamos el horario. Puedes apartar uno nuevo.'],
				CANCELED: ['ca-warn', 'La reserva se canceló.', 'No se realizó ningún cobro. Puedes intentar de nuevo.'],
				NEEDS_REVIEW: ['ca-warn', 'Recibimos tu pago y lo estamos revisando.', 'El negocio se pondrá en contacto contigo.'],
			};
			const [cls, title, detail] = messages[booking.status] || ['ca-warn', booking.status_label, ''];
			result.className = `ca-result ${cls}`;
			result.appendChild(el('h3', {}, title));
			result.appendChild(el('p', {}, detail));
			if (booking.status === 'EXPIRED' || booking.status === 'CANCELED') {
				const again = el('button', { type: 'button', class: 'ca-button' }, 'Elegir otro horario');
				again.addEventListener('click', () => (state.service ? openSlots() : showStep(1)));
				result.appendChild(again);
			}
		}

		// Recordar la reserva en curso si recargan la página (si el navegador lo permite).
		function remember(token) { try { sessionStorage.setItem(STORAGE_KEY, token); } catch (e) { /* sin almacenamiento */ } }
		function forget() { try { sessionStorage.removeItem(STORAGE_KEY); } catch (e) { /* sin almacenamiento */ } }
		async function resume() {
			let token = null;
			try { token = sessionStorage.getItem(STORAGE_KEY); } catch (e) { /* sin almacenamiento */ }
			if (!token || !/^[a-f0-9]{32}$/.test(token)) { return false; }
			try {
				const booking = await api(`/bookings/${token}`);
				if (booking.status === 'HOLD') { showPayment(booking); return true; }
			} catch (e) { /* ignorar */ }
			forget();
			return false;
		}

		root.querySelector('[data-ca-date]').addEventListener('change', (event) => {
			const offset = Math.round((Date.parse(`${event.target.value}T12:00:00Z`) - Date.parse(`${localDate(0)}T12:00:00Z`)) / 864e5);
			if (Number.isFinite(offset) && offset >= 0 && offset <= cfg.daysAhead) { state.weekOffset = Math.floor(offset / 7) * 7; loadWeek(); }
			loadSlots();
		});
		root.querySelector('[data-ca-week-prev]').addEventListener('click', () => { state.weekOffset = Math.max(0, state.weekOffset - 7); loadWeek(); });
		root.querySelector('[data-ca-week-next]').addEventListener('click', () => { state.weekOffset += 7; loadWeek(); });
		root.querySelector('[data-ca-form]').addEventListener('submit', submit);
		root.querySelectorAll('[data-ca-back]').forEach((b) => b.addEventListener('click', () => showStep(Number(b.dataset.caBack))));

		loadServices();
		resume();
	}

	document.addEventListener('DOMContentLoaded', () => {
		document.querySelectorAll('[data-ca-root]').forEach(init);
	});
}());
