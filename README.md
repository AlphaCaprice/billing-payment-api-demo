# Асинхронный сервис обработки платежей

## Обзор

Сервис принимает запрос на платёж и сразу возвращает его идентификатор. Платёж обрабатывается асинхронно. Клиент может запросить состояние через API и получает уведомление по указанному адресу webhook.

**Стек:** Python 3.14, Poetry, FastAPI, Pydantic v2, PostgreSQL, SQLAlchemy 2.0, Alembic, RabbitMQ, aiohttp.

### Архитектура

![Схема обработки платежей от API до вебхука и очереди ошибок](architecture.png)

1. API в одной транзакции PostgreSQL создаёт платёж в статусе `pending` и запись в `payment_outbox`.
2. Отдельный публикатор отправляет событие в `payments.new`. После подтверждения RabbitMQ он удаляет запись из outbox. 
При ошибке публикации задержка начинается с 1 секунды и удваивается до 10 минут. Попытки продолжаются до успешной публикации.
3. Обработчик очереди вызывает эмулятор шлюза и сохраняет итоговый статус до отправки webhook. 
После ответа `2xx` он записывает `webhook_delivered_at` и подтверждает сообщение.
4. RabbitMQ делает до трёх попыток обработки сообщения: первая сразу, повторы через 1 и 2 секунды. 
После третьей ошибки сообщение остаётся в `payments.dlq` до ручного разбора. Последний сохранённый статус платежа доступен через API.


## Ручная проверка

### 1. Запустить сервисы и webhook receiver

В первом терминале запустите основной стек. Логи PostgreSQL, RabbitMQ, API, публикатора outbox и обработчика очереди будут видны сразу.

```bash
docker compose up --build
```

Во втором терминале запустите [webhook receiver](scripts/webhook_receiver.py) с профилем `demo`. В этом терминале будут видны его логи.

```bash
docker compose --profile demo up webhook-receiver
```

Дождитесь запуска API и строки `Running on http://0.0.0.0:8765` у webhook receiver. Следующие команды выполняйте в третьем терминале.

- API применяет миграции Alembic перед запуском.
- Документация API доступна на [localhost:8000/docs](http://localhost:8000/docs), интерфейс RabbitMQ — на [localhost:15672](http://localhost:15672/) с логином и паролем `billing`.
- Ключ API по умолчанию — `development-key`. Его можно изменить через `API_KEY`.
- Порты настраиваются через `API_PORT`, `POSTGRES_PORT`, `RABBITMQ_PORT` и `RABBITMQ_MANAGEMENT_PORT`.

### 2. Создать платёж и увидеть outbox в PostgreSQL

Приостановите фоновые процессы, чтобы успеть посмотреть состояние до обработки:

```bash
docker compose stop outbox-publisher queue-consumer
```

В том же терминале отправьте запрос. Пример использует стандартный порт API и ключ из Compose. Если вы меняли их, подставьте свои значения.

```bash
PAYMENT_RESPONSE=$(curl --fail-with-body --silent --show-error \
  -X POST http://localhost:8000/api/v1/payments \
  -H 'X-API-Key: development-key' \
  -H "Idempotency-Key: demo-$(date +%s)" \
  -H 'Content-Type: application/json' \
  -d '{"amount":"12.50","currency":"RUB","description":"Демонстрационный платёж","webhook_url":"http://webhook-receiver:8765/hook"}')

printf '%s\n' "$PAYMENT_RESPONSE"
PAYMENT_ID=$(printf '%s\n' "$PAYMENT_RESPONSE" | docker compose exec -T api \
  python -c 'import json, sys; print(json.load(sys.stdin)["payment_id"])')
```

Посмотрите обе записи. Платёж ещё `pending`, а событие ожидает публикации:

```bash
docker compose exec -T postgres psql -U billing -d billing -v payment_id="$PAYMENT_ID" <<'SQL'
SELECT payment_id, amount, status, processed_at, webhook_delivered_at
FROM payments WHERE payment_id = :'payment_id'::uuid;

SELECT payment_id, failed_attempts, next_attempt_at
FROM payment_outbox WHERE payment_id = :'payment_id'::uuid;
SQL
```

### 3. Посмотреть очередь, webhook и итоговый статус

Сначала запустите только публикатор и проверьте очередь RabbitMQ. Если сообщение ещё не появилось, повторите вторую команду через секунду:

```bash
docker compose start outbox-publisher
docker compose exec -T rabbitmq rabbitmqctl list_queues name messages_ready messages_unacknowledged
```

Сообщение видно в `payments.new`. После подтверждения брокера запись исчезает из `payment_outbox`. Чтобы увидеть сам JSON с `payment_id`, прочитайте одно сообщение через Management API с возвратом в очередь:

```bash
curl --fail-with-body --silent --show-error -u billing:billing \
  -H 'Content-Type: application/json' \
  -d '{"count":1,"ackmode":"ack_requeue_true","encoding":"auto","truncate":4096}' \
  'http://localhost:15672/api/queues/%2F/payments.new/get'
```

Этот запрос возвращает сообщение обратно после чтения. Счётчики и содержимое также доступны в интерфейсе RabbitMQ в разделе очередей. [Справка по Management API](https://www.rabbitmq.com/docs/http-api-reference#post-apiqueuesvhostnameget)

Запустите обработчик:

```bash
docker compose start queue-consumer
```

После появления строки `POST /hook` со статусом `200` в терминале с webhook receiver запросите итоговое состояние платежа:

```bash
curl --fail-with-body --silent --show-error \
  -H 'X-API-Key: development-key' \
  "http://localhost:8000/api/v1/payments/${PAYMENT_ID}"
```

Ожидается статус `succeeded` или `failed` и заполненные `processed_at` и `webhook_delivered_at`. Если метка доставки ещё `null`, повторите GET. В PostgreSQL те же поля видны в запросе к `payments` из предыдущего шага.

### 4. Проверить повторы и DLQ

Во втором терминале остановите webhook receiver через `Ctrl+C` и запустите его с ответом `500`:

```bash
WEBHOOK_RECEIVER_STATUS=500 docker compose --profile demo up webhook-receiver
```

Оставьте публикатор и обработчик запущенными. Создайте новый платёж с новым `Idempotency-Key` и тем же URL `http://webhook-receiver:8765/hook`. В логах webhook receiver появятся три запроса `POST /hook` со статусом `500`. После третьей ошибки счётчик `messages_ready` очереди `payments.dlq` увеличится. GET покажет итоговый статус платежа, а `webhook_delivered_at` останется `null`.

Чтобы остановить стек с сохранением данных, нажмите `Ctrl+C` в обоих терминалах и выполните `docker compose --profile demo down`.

## Автоматические тесты

При запущенном Docker достаточно одной команды из корня репозитория:

```bash
make all               # Ruff с автоисправлениями, mypy и все тесты с общим порогом покрытия 95%
make test-integration  # Только интеграционные тесты с отчётом по покрытию
```

Для `make all` нужен Poetry на хосте для запуска Ruff и mypy. Тестовый прогон поднимает PostgreSQL и RabbitMQ в отдельном Compose-проекте и удаляет контейнеры и тома после завершения. `make test-integration` запускает только интеграционные сценарии в Docker. Тест повторной доставки вебхука использует штатную очередь `payments.new` и её политику повторов.

## Локальная разработка

Для работы на хосте понадобятся Python 3.14 и Poetry. Если используете direnv, сначала разрешите конфигурацию проекта:

```bash
direnv allow
poetry install
```

Отдельные проверки запускаются на хосте:

```bash
make test   # Юнит-тесты из tests/, без Docker и БД
make ruff  # Проверка Ruff с применением доступных исправлений
make mypy  # Проверка типов
```

Чтобы запустить Python-процессы на хосте, поднимите только зависимости:

```bash
docker compose up -d --wait postgres rabbitmq

export DATABASE_URL='postgresql+asyncpg://billing:billing@127.0.0.1:55432/billing'
export RABBITMQ_URL='amqp://billing:billing@127.0.0.1:5672/'
export API_KEY='development-key'

poetry run alembic upgrade head
poetry run uvicorn billing_payment:app --reload
```

Публикатор и обработчик запускаются в отдельных терминалах с теми же переменными окружения:

```bash
poetry run python -m billing_payment.services.payment_outbox
poetry run python -m billing_payment.rabbitmq.consumer
```

Публикатор подключается к RabbitMQ при запуске. Если брокер недоступен, процесс завершается с ошибкой. После успешного запуска сбои публикации обрабатываются по расписанию outbox.

Если обработчик запущен командой `poetry run python -m billing_payment.rabbitmq.consumer` на хосте, запустите webhook receiver там же командой `poetry run python scripts/webhook_receiver.py`. Для этого режима укажите в запросе `webhook_url` равным `http://127.0.0.1:8765/hook`.
