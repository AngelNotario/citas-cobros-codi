"""Repositorios en DynamoDB (diseño de una sola tabla).

Llaves (todas las de un negocio comparten partición → aislamiento por negocio):

| Elemento                  | PK                 | SK                    |
|---------------------------|--------------------|-----------------------|
| Negocio                   | TENANT#{tenantId}  | PROFILE               |
| Cobro                     | TENANT#{tenantId}  | CHARGE#{chargeId}     |
| Llave de idempotencia     | TENANT#{tenantId}  | IDEMP#{key}           |
| Id del proveedor → cobro  | TENANT#{tenantId}  | PROVIDER#{providerId} |
| Evento ya procesado       | TENANT#{tenantId}  | EVENT#{eventId}       |

- Las búsquedas por llave de idempotencia y por id de pey son lecturas directas
  con consistencia fuerte (sin índices secundarios, que son eventualmente
  consistentes y podrían no encontrar un cobro recién creado).
- Bloqueo optimista: cada cobro guarda `version`; save() solo escribe si la
  versión en la tabla sigue siendo la esperada.
- Los eventos procesados expiran solos con el atributo TTL `ttl` (30 días).
"""

from __future__ import annotations

import json
import time
from datetime import datetime
from decimal import Decimal
from typing import Any

from botocore.exceptions import ClientError

from citas_cobros.application.errors import ConcurrencyConflict
from citas_cobros.domain import (
    Charge,
    ChargeMethod,
    ChargeStatus,
    ExtraPayment,
    Money,
    PhoneNumber,
)
from citas_cobros.domain.tenant import Tenant, TenantStatus

EVENT_TTL_SECONDS = 30 * 24 * 3600


def _tenant_pk(tenant_id: str) -> str:
    return f"TENANT#{tenant_id}"


def _is_conditional_failure(exc: ClientError) -> bool:
    code = exc.response.get("Error", {}).get("Code", "")
    if code == "ConditionalCheckFailedException":
        return True
    if code == "TransactionCanceledException":
        reasons = exc.response.get("CancellationReasons") or []
        return any(r.get("Code") == "ConditionalCheckFailed" for r in reasons)
    return False


# ── Conversión Charge ↔ ítem ────────────────────────────────────────────────


def charge_to_item(charge: Charge) -> dict[str, Any]:
    item: dict[str, Any] = {
        "PK": _tenant_pk(charge.tenant_id),
        "SK": f"CHARGE#{charge.id}",
        "type": "CHARGE",
        "charge_id": charge.id,
        "tenant_id": charge.tenant_id,
        "booking_ref": charge.booking_ref,
        "amount": str(charge.amount),
        "method": str(charge.method),
        "status": str(charge.status),
        "created_at": charge.created_at.isoformat(),
        "expires_at": charge.expires_at.isoformat(),
        "version": charge.version,
        "livemode": charge.livemode,
    }
    optional = {
        "phone": charge.phone.digits if charge.phone else None,
        "idempotency_key": charge.idempotency_key,
        "provider_charge_id": charge.provider_charge_id,
        "qr_string": charge.qr_string,
        "payment_url": charge.payment_url,
        "provider_transaction_id": charge.provider_transaction_id,
        "paid_amount": str(charge.paid_amount) if charge.paid_amount else None,
        "paid_at": charge.paid_at.isoformat() if charge.paid_at else None,
        "review_reason": charge.review_reason,
        "cancel_reason": charge.cancel_reason,
        "tracking_key": charge.tracking_key,
        "extra_payments": json.dumps(
            [
                {
                    "transaction_id": p.transaction_id,
                    "amount": str(p.amount),
                    "paid_at": p.paid_at.isoformat(),
                    "tracking_key": p.tracking_key,
                }
                for p in charge.extra_payments
            ]
        )
        if charge.extra_payments
        else None,
    }
    item.update({k: v for k, v in optional.items() if v is not None})
    return item


def item_to_charge(item: dict[str, Any]) -> Charge:
    def dt(key: str) -> datetime | None:
        return datetime.fromisoformat(item[key]) if item.get(key) else None

    return Charge(
        id=item["charge_id"],
        tenant_id=item["tenant_id"],
        booking_ref=item["booking_ref"],
        amount=Money.of(item["amount"]),
        method=ChargeMethod(item["method"]),
        created_at=dt("created_at"),
        expires_at=dt("expires_at"),
        status=ChargeStatus(item["status"]),
        phone=PhoneNumber.of(item["phone"]) if item.get("phone") else None,
        idempotency_key=item.get("idempotency_key"),
        provider_charge_id=item.get("provider_charge_id"),
        qr_string=item.get("qr_string"),
        payment_url=item.get("payment_url"),
        provider_transaction_id=item.get("provider_transaction_id"),
        paid_amount=Money.of(item["paid_amount"]) if item.get("paid_amount") else None,
        paid_at=dt("paid_at"),
        review_reason=item.get("review_reason"),
        cancel_reason=item.get("cancel_reason"),
        tracking_key=item.get("tracking_key"),
        livemode=bool(item.get("livemode", True)),
        extra_payments=[
            ExtraPayment(
                transaction_id=p["transaction_id"],
                amount=Money.of(p["amount"]),
                paid_at=datetime.fromisoformat(p["paid_at"]),
                tracking_key=p.get("tracking_key"),
            )
            for p in json.loads(item.get("extra_payments") or "[]")
        ],
        version=int(item.get("version", 0)),
    )


# ── Repositorio de cobros ───────────────────────────────────────────────────


class DynamoChargeRepository:
    def __init__(self, client: Any, table_name: str) -> None:
        # client = boto3.client("dynamodb"); se usan los (de)serializadores de boto3.
        from boto3.dynamodb.types import TypeDeserializer, TypeSerializer

        self._client = client
        self._table = table_name
        self._ser = TypeSerializer()
        self._de = TypeDeserializer()

    # Serialización de bajo nivel
    def _dump(self, item: dict[str, Any]) -> dict[str, Any]:
        return {k: self._ser.serialize(_to_dynamo(v)) for k, v in item.items()}

    def _load(self, raw: dict[str, Any]) -> dict[str, Any]:
        return {k: _from_dynamo(self._de.deserialize(v)) for k, v in raw.items()}

    def _key(self, tenant_id: str, sk: str) -> dict[str, Any]:
        return self._dump({"PK": _tenant_pk(tenant_id), "SK": sk})

    def add(self, charge: Charge) -> None:
        operations: list[dict[str, Any]] = [
            {
                "Put": {
                    "TableName": self._table,
                    "Item": self._dump(charge_to_item(charge)),
                    "ConditionExpression": "attribute_not_exists(PK)",
                }
            }
        ]
        if charge.idempotency_key:
            operations.append(
                {
                    "Put": {
                        "TableName": self._table,
                        "Item": self._dump(
                            {
                                "PK": _tenant_pk(charge.tenant_id),
                                "SK": f"IDEMP#{charge.idempotency_key}",
                                "type": "IDEMPOTENCY",
                                "charge_id": charge.id,
                            }
                        ),
                        "ConditionExpression": "attribute_not_exists(PK)",
                    }
                }
            )
        if charge.provider_charge_id:
            operations.append(self._provider_mapping_op(charge))
        try:
            self._client.transact_write_items(TransactItems=operations)
        except ClientError as exc:
            if _is_conditional_failure(exc):
                raise ConcurrencyConflict(
                    "El cobro o su llave de idempotencia ya existen."
                ) from exc
            raise

    def save(self, charge: Charge, expected_version: int) -> None:
        operations: list[dict[str, Any]] = [
            {
                "Put": {
                    "TableName": self._table,
                    "Item": self._dump(charge_to_item(charge)),
                    "ConditionExpression": "attribute_exists(PK) AND version = :expected",
                    "ExpressionAttributeValues": self._dump({":expected": expected_version}),
                }
            }
        ]
        if charge.provider_charge_id:
            operations.append(self._provider_mapping_op(charge))
        try:
            self._client.transact_write_items(TransactItems=operations)
        except ClientError as exc:
            if _is_conditional_failure(exc):
                raise ConcurrencyConflict(
                    f"El cobro {charge.id} cambió mientras se procesaba."
                ) from exc
            raise

    def get(self, tenant_id: str, charge_id: str) -> Charge | None:
        response = self._client.get_item(
            TableName=self._table,
            Key=self._key(tenant_id, f"CHARGE#{charge_id}"),
            ConsistentRead=True,
        )
        raw = response.get("Item")
        return item_to_charge(self._load(raw)) if raw else None

    def find_by_provider_id(self, tenant_id: str, provider_charge_id: str) -> Charge | None:
        return self._follow(tenant_id, f"PROVIDER#{provider_charge_id}")

    def find_by_idempotency_key(self, tenant_id: str, key: str) -> Charge | None:
        return self._follow(tenant_id, f"IDEMP#{key}")

    def _follow(self, tenant_id: str, sk: str) -> Charge | None:
        response = self._client.get_item(
            TableName=self._table, Key=self._key(tenant_id, sk), ConsistentRead=True
        )
        raw = response.get("Item")
        if not raw:
            return None
        return self.get(tenant_id, self._load(raw)["charge_id"])

    def _provider_mapping_op(self, charge: Charge) -> dict[str, Any]:
        # Idempotente: se puede reescribir si apunta al mismo cobro; falla si apunta a otro.
        return {
            "Put": {
                "TableName": self._table,
                "Item": self._dump(
                    {
                        "PK": _tenant_pk(charge.tenant_id),
                        "SK": f"PROVIDER#{charge.provider_charge_id}",
                        "type": "PROVIDER_MAPPING",
                        "charge_id": charge.id,
                    }
                ),
                "ConditionExpression": "attribute_not_exists(PK) OR charge_id = :cid",
                "ExpressionAttributeValues": self._dump({":cid": charge.id}),
            }
        }


# ── Eventos procesados (idempotencia de webhooks) ───────────────────────────


class DynamoProcessedEventLog:
    def __init__(self, client: Any, table_name: str, *, clock=time.time) -> None:
        self._client = client
        self._table = table_name
        self._clock = clock

    def mark_if_new(self, tenant_id: str, event_id: str) -> bool:
        try:
            self._client.put_item(
                TableName=self._table,
                Item={
                    "PK": {"S": _tenant_pk(tenant_id)},
                    "SK": {"S": f"EVENT#{event_id}"},
                    "type": {"S": "PROCESSED_EVENT"},
                    "ttl": {"N": str(int(self._clock()) + EVENT_TTL_SECONDS)},
                },
                ConditionExpression="attribute_not_exists(PK)",
            )
            return True
        except ClientError as exc:
            if _is_conditional_failure(exc):
                return False
            raise

    def forget(self, tenant_id: str, event_id: str) -> None:
        self._client.delete_item(
            TableName=self._table,
            Key={"PK": {"S": _tenant_pk(tenant_id)}, "SK": {"S": f"EVENT#{event_id}"}},
        )


# ── Negocios ────────────────────────────────────────────────────────────────


class DynamoTenantRepository:
    def __init__(self, client: Any, table_name: str) -> None:
        self._client = client
        self._table = table_name

    def get(self, tenant_id: str) -> Tenant | None:
        response = self._client.get_item(
            TableName=self._table,
            Key={"PK": {"S": _tenant_pk(tenant_id)}, "SK": {"S": "PROFILE"}},
            ConsistentRead=True,
        )
        raw = response.get("Item")
        if not raw:
            return None
        return Tenant(
            id=tenant_id,
            name=raw["name"]["S"],
            callback_url=raw["callback_url"]["S"],
            status=TenantStatus(raw["status"]["S"]),
            bank_account_id=raw["bank_account_id"]["S"] if "bank_account_id" in raw else None,
        )

    def put(self, tenant: Tenant) -> None:
        item = {
            "PK": {"S": _tenant_pk(tenant.id)},
            "SK": {"S": "PROFILE"},
            "type": {"S": "TENANT"},
            "name": {"S": tenant.name},
            "callback_url": {"S": tenant.callback_url},
            "status": {"S": str(tenant.status)},
        }
        if tenant.bank_account_id:
            item["bank_account_id"] = {"S": tenant.bank_account_id}
        self._client.put_item(TableName=self._table, Item=item)


# ── Utilidades de tipos ─────────────────────────────────────────────────────


def _to_dynamo(value: Any) -> Any:
    # DynamoDB no acepta float; los enteros se guardan como Decimal.
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return Decimal(value)
    return value


def _from_dynamo(value: Any) -> Any:
    if isinstance(value, Decimal) and value == value.to_integral_value():
        return int(value)
    return value
