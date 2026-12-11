"""Локальная заглушка для приёма вебхуков."""

import argparse
import logging

from aiohttp import web


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--status', type=int, choices=(200, 500), default=200)
    args = parser.parse_args()

    async def receive(_request: web.Request) -> web.Response:
        body = await _request.json()
        logging.info(f"Webhook received: {_request.method} {body}")
        return web.Response(status=args.status)

    app = web.Application()
    app.router.add_post('/hook', receive)
    logging.basicConfig(level=logging.INFO)
    web.run_app(app, host=args.host, port=args.port)


if __name__ == '__main__':
    main()
