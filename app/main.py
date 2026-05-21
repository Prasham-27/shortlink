from contextlib import asynccontextmanager
import os

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
import redis.asyncio as redis

from app.database import init_db
from app.rate_limiter import SlidingWindowRateLimiter
from app.routes.shortener import router as shortener_router

templates = Jinja2Templates(directory="app/templates")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    redis_client = redis.from_url(redis_url, decode_responses=True)
    app.state.redis = redis_client
    app.state.rate_limiter = SlidingWindowRateLimiter(
        redis_client=redis_client,
        limit=int(os.getenv("RATE_LIMIT_REQUESTS", "10")),
        window_seconds=int(os.getenv("RATE_LIMIT_WINDOW_SECONDS", "60")),
    )
    try:
        yield
    finally:
        await redis_client.aclose()


app = FastAPI(
    title="shortlink",
    description="Production-style URL shortener with Redis sliding-window rate limiting.",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(shortener_router)


@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request) -> HTMLResponse:
    return templates.TemplateResponse("dashboard.html", {"request": request})
