from fastapi import Depends, FastAPI

from billing_payment.db import database_lifespan
from billing_payment.web.apis.payments import router
from billing_payment.web.depends import authenticate


app: FastAPI = FastAPI(lifespan=database_lifespan, dependencies=[Depends(authenticate)])
app.include_router(router)
