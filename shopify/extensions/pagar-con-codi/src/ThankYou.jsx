// BORRADOR: nombres de la API por verificar con la plantilla oficial de la CLI.
import '@shopify/ui-extensions/preact';
import {render} from 'preact';
import {PAY_START_URL} from './config.js';

export default async () => {
  render(<Extension />, document.body);
};

function Extension() {
  const orderId = shopify.orderConfirmation?.value?.order?.id;
  const shop = shopify.shop?.myshopifyDomain;
  // Solo pedidos con forma de pago manual (CoDi se configura como método manual).
  const options = shopify.selectedPaymentOptions?.value ?? [];
  if (!orderId || !shop) return null;
  if (options.length && !options.some((o) => o.type === 'manualPayment')) return null;

  const url = `${PAY_START_URL}?shop=${encodeURIComponent(shop)}&order=${encodeURIComponent(orderId)}`;
  return (
    <s-banner heading="Paga tu pedido con CoDi" tone="info">
      <s-stack gap="base">
        <s-text>
          Si elegiste CoDi, termina el pago desde la app de tu banco: código QR, solicitud al
          celular o link de pago. Sin comisiones.
        </s-text>
        <s-link href={url} target="_blank">Pagar con CoDi</s-link>
      </s-stack>
    </s-banner>
  );
}
