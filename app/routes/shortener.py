from __future__ import annotations

import os
import random
import string

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import ShortURL
from app.rate_limiter import SlidingWindowRateLimiter
from app.schemas import ShortenRequest, ShortenResponse, ShortURLListItem, URLListResponse

router = APIRouter()

BASE62 = string.ascii_letters + string.digits
CODE_LENGTH = 7
MAX_CODE_ATTEMPTS = 10


def get_base_url(request: Request) -> str:
    configured = os.getenv("BASE_URL")
    if configured:
        return configured.rstrip("/")
    return str(request.base_url).rstrip("/")


def get_client_ip(request: Request) -> str:
    forwarded_for = request.headers.get("x-forwarded-for")
    if forwarded_for:
        return forwarded_for.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


async def get_rate_limiter(request: Request) -> SlidingWindowRateLimiter:
    return request.app.state.rate_limiter


def make_short_code() -> str:
    return "".join(random.SystemRandom().choice(BASE62) for _ in range(CODE_LENGTH))


async def create_unique_short_code(db: AsyncSession) -> str:
    for _ in range(MAX_CODE_ATTEMPTS):
        code = make_short_code()
        existing = await db.scalar(select(ShortURL.id).where(ShortURL.short_code == code))
        if existing is None:
            return code
    raise HTTPException(status_code=500, detail="Unable to allocate a unique short code.")


@router.post("/api/shorten", response_model=ShortenResponse, status_code=status.HTTP_201_CREATED)
async def shorten_url(
    payload: ShortenRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    rate_limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
) -> ShortenResponse:
    client_ip = get_client_ip(request)
    rate_limit = await rate_limiter.allow(f"shorten:{client_ip}")

    response.headers["X-RateLimit-Limit"] = str(rate_limit.limit)
    response.headers["X-RateLimit-Remaining"] = str(rate_limit.remaining)

    if not rate_limit.allowed:
        response.headers["Retry-After"] = str(rate_limit.retry_after)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Try again shortly.",
            headers={"Retry-After": str(rate_limit.retry_after)},
        )

    code = await create_unique_short_code(db)
    original_url = str(payload.original_url)
    short_url = ShortURL(short_code=code, original_url=original_url)

    db.add(short_url)
    await db.commit()
    await db.refresh(short_url)

    return ShortenResponse(
        short_code=short_url.short_code,
        short_url=f"{get_base_url(request)}/{short_url.short_code}",
        original_url=short_url.original_url,
    )


@router.get("/api/urls", response_model=URLListResponse)
async def list_urls(
    request: Request,
    page: int = 1,
    limit: int = 20,
    db: AsyncSession = Depends(get_db),
) -> URLListResponse:
    page = max(page, 1)
    limit = min(max(limit, 1), 100)
    offset = (page - 1) * limit

    total = await db.scalar(select(func.count()).select_from(ShortURL))
    result = await db.execute(
        select(ShortURL)
        .order_by(ShortURL.created_at.desc())
        .offset(offset)
        .limit(limit)
    )
    rows = result.scalars().all()
    base_url = get_base_url(request)

    items = [
        ShortURLListItem(
            short_code=row.short_code,
            short_url=f"{base_url}/{row.short_code}",
            original_url=row.original_url,
            total_clicks=row.total_clicks,
            created_at=row.created_at,
        )
        for row in rows
    ]

    return URLListResponse(items=items, page=page, limit=limit, total=total or 0)


@router.get("/{short_code}")
async def redirect_short_code(short_code: str, db: AsyncSession = Depends(get_db)) -> RedirectResponse:
    short_url = await db.scalar(select(ShortURL).where(ShortURL.short_code == short_code))
    if short_url is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Short URL not found.")

    short_url.total_clicks += 1
    await db.commit()

    return RedirectResponse(url=short_url.original_url, status_code=status.HTTP_301_MOVED_PERMANENTLY)
