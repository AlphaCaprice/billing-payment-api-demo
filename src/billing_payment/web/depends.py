import os
from hmac import compare_digest
from typing import Annotated

from fastapi import Header, HTTPException


def authenticate(x_api_key: Annotated[str | None, Header()] = None) -> None:
    if x_api_key is None or not compare_digest(x_api_key.encode(), os.environ['API_KEY'].encode()):
        raise HTTPException(status_code=401, detail='Invalid API key')
