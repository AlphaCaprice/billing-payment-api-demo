from decimal import Decimal

import pytest
from pydantic import ValidationError

from billing_payment.web.entities.payments import CreatePaymentV1Request


PAYMENT_BODY = {'currency': 'RUB', 'description': '', 'webhook_url': 'https://example.org/hook'}


@pytest.mark.parametrize('amount', ['12.50', 12.5])
def test_payment_request__valid_amount__normalizes_to_decimal(amount: str | float) -> None:
    # arrange && act
    """Проверяет преобразование суммы из строки или числа в Decimal и пустые метаданные по умолчанию."""
    payment = CreatePaymentV1Request.model_validate({**PAYMENT_BODY, 'amount': amount})

    # assert
    assert isinstance(payment.amount, Decimal)
    assert payment.amount == Decimal('12.50')
    assert payment.metadata == {}


@pytest.mark.parametrize('amount', ['0', '-0.01', '12.345', '10000000000.00'])
def test_payment_request__invalid_amount__raises_validation_error(amount: str) -> None:
    # arrange && act
    """Проверяет, что ошибка валидации указывает на поле суммы."""
    with pytest.raises(ValidationError) as error:
        CreatePaymentV1Request.model_validate({**PAYMENT_BODY, 'amount': amount})

    # assert
    assert error.value.errors()[0]['loc'] == ('amount',)
