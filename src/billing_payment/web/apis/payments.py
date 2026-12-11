from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException

from billing_payment.services.payments import DuplicatedPaymentError, create_payment, get_payment
from billing_payment.web.custom_routes import DecimalRoute
from billing_payment.web.entities.payments import CreatePaymentV1Request, CreatePaymentV1Response, GetPaymentV1Response


router = APIRouter(route_class=DecimalRoute)


@router.post('/api/v1/payments', status_code=200)
async def create(
    *, request: CreatePaymentV1Request, idempotency_key: Annotated[str, Header()]
) -> CreatePaymentV1Response:
    try:
        payment = await create_payment(
            amount=request.amount,
            currency=request.currency,
            description=request.description,
            metadata=request.metadata,
            webhook_url=str(request.webhook_url),
            idempotency_key=idempotency_key,
        )
    except DuplicatedPaymentError as exc:
        raise HTTPException(status_code=400, detail='Платёж с таким Idempotency-Key уже создан') from exc
    return CreatePaymentV1Response.model_validate(payment, from_attributes=True)


@router.get('/api/v1/payments/{payment_id}')
async def get(*, payment_id: UUID) -> GetPaymentV1Response:
    payment = await get_payment(payment_id=payment_id)
    if payment is None:
        raise HTTPException(status_code=404, detail='Payment not found')
    return GetPaymentV1Response.model_validate(payment, from_attributes=True)
