from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi.encoders import jsonable_encoder
from pydantic import UUID4, BaseModel, Field, HttpUrl, JsonValue, field_serializer, field_validator


class CreatePaymentV1Request(BaseModel):
    amount: Annotated[Decimal, Field(gt=0, decimal_places=2, max_digits=12)]
    currency: Literal['RUB', 'USD', 'EUR']
    description: str
    metadata: dict[str, JsonValue] = Field(default_factory=dict)
    webhook_url: HttpUrl

    @field_validator('metadata', mode='before')
    @classmethod
    def normalize_metadata(cls, value: Any) -> Any:
        return jsonable_encoder(value) if isinstance(value, dict) else value


class CreatePaymentV1Response(BaseModel):
    payment_id: UUID4
    status: Literal['pending', 'succeeded', 'failed']
    created_at: datetime


class GetPaymentV1Response(CreatePaymentV1Request, CreatePaymentV1Response):
    metadata: dict[str, JsonValue] = Field(validation_alias='payment_metadata', serialization_alias='metadata')
    idempotency_key: str
    processed_at: datetime | None
    webhook_delivered_at: datetime | None

    @field_serializer('amount')
    def serialize_amount(self, value: Decimal) -> str:
        return format(value, '.2f')
