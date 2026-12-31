from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.accounts.routes import router
from app.database import initialize
from app.business.routes import router as business_router
from app.accounts.security import signing_key
from app.mission.routes import router as mission_router


@asynccontextmanager
async def lifespan(_: FastAPI):
    signing_key()
    initialize()
    from app.mission.jobs import start_worker, stop_worker
    start_worker()
    from app.channels.automation import start_worker as start_channels, stop_worker as stop_channels
    start_channels()
    try:
        yield
    finally:
        stop_channels()
        stop_worker()


app = FastAPI(title="Reachwork accounts", lifespan=lifespan)
app.include_router(router, prefix="/api")
app.include_router(business_router, prefix="/api")
app.include_router(mission_router, prefix="/api")


@app.exception_handler(RequestValidationError)
async def invalid_input(_: Request, exc: RequestValidationError):
    fields = {error["loc"][-1] for error in exc.errors() if error["loc"]}
    if "password" in fields:
        message = "Password must contain 8 to 128 characters."
    elif "email" in fields:
        message = "Enter a valid email address."
    else:
        message = "Check the information you entered and try again."
    return JSONResponse(status_code=422, content={"detail": message})


@app.get("/health")
def health():
    return {"status": "ok"}

from app.mission.agents import router as agents_router
app.include_router(agents_router, prefix="/api")

from app.mission.google import router as google_router
from app.mission.jobs import router as execution_router
from app.mission.documents import router as document_router
app.include_router(google_router,prefix="/api")
app.include_router(execution_router,prefix="/api")
app.include_router(document_router,prefix="/api")

@app.middleware("http")
async def redact_google_callback_query(request: Request, call_next):
    try:
        return await call_next(request)
    finally:
        if request.url.path == "/api/google/callback":
            request.scope["query_string"] = b""

from app.mission.voice import router as voice_router
app.include_router(voice_router,prefix="/api")

from app.mission.hierarchy import router as hierarchy_router
from app.mission.leads import router as leads_router
app.include_router(hierarchy_router,prefix="/api")
app.include_router(leads_router,prefix="/api")

from app.channels.routes import router as channels_router
app.include_router(channels_router,prefix="/api")

from app.channels.policy_routes import router as channel_policy_router
app.include_router(channel_policy_router,prefix='/api')

app.include_router(channels_router,prefix='/api')

