// BORRADOR: nombres de la API por verificar con la plantilla oficial de la CLI.
import '@shopify/ui-extensions/preact';
import {render} from 'preact';

export default async () => {
  render(<Extension />, document.body);
};

function metafield(key) {
  const list = shopify.appMetafields?.value ?? [];
  return list.find((m) => m.metafield?.namespace === 'codi' && m.metafield?.key === key)
    ?.metafield?.value;
}

function Extension() {
  // Solo los pedidos CoDi tienen el link de pago (lo guarda el conector al crearse el pedido).
  const payUrl = metafield('pay_url');
  const tracking = metafield('tracking_key');
  if (!payUrl) return null;
  if (tracking) {
    return (
      <s-banner heading="Pago CoDi recibido" tone="success">
        <s-text>Clave de rastreo: {tracking}</s-text>
      </s-banner>
    );
  }
  return (
    <s-banner heading="Tu pedido espera el pago con CoDi" tone="warning">
      <s-stack gap="base">
        <s-text>Págalo desde la app de tu banco, sin comisiones.</s-text>
        <s-link href={payUrl} target="_blank">Pagar con CoDi</s-link>
      </s-stack>
    </s-banner>
  );
}
