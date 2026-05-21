# shortlink

A production-style URL shortener with a polished dashboard and a from-scratch Redis sliding window rate limiter.

> MVP note: this build intentionally implements the scoped core from the prompt: URL creation, 301 redirects with click counts, the dashboard table, Docker, and the standalone rate limiter. Raw click-event analytics, Chart.js panels, deletion, and tests are documented as the next layer rather than claimed as complete.

## Live Demo

Screenshot placeholder: run the app locally and capture the dashboard at `http://localhost:8000`.

Run locally with:

```bash
docker-compose up
```

Then open [http://localhost:8000](http://localhost:8000).

## Features

- Create 7-character base62 short codes with collision-safe retries.
- Redirect short links with permanent `301` responses.
- Track total redirect clicks per short URL.
- List recent short URLs in a responsive browser dashboard.
- Enforce `10` shorten requests per IP per minute with a Redis-backed sliding window rate limiter.
- Ship as a Dockerized FastAPI app with Redis through `docker-compose`.

## System Design

The MVP database schema keeps the redirect path intentionally lean: a single `short_urls` table stores `short_code`, `original_url`, `total_clicks`, and `created_at`. That keeps lookup latency straightforward because the redirect endpoint does one indexed query by `short_code`, increments a counter, and returns the target. In a full analytics build, I would split this into two tables: `short_urls` for the canonical URL record and `click_events` for immutable raw events. Two tables keep the hot redirect lookup small while preserving detailed event history for referrers, timestamps, anonymized IPs, and browser/device analysis.

The rate limiter is the main systems-design component. It uses Redis sorted sets where the member is a unique request id and the score is the request timestamp. Every incoming `POST /api/shorten` trims timestamps older than the current window, counts the remaining members, and admits the request only if the count is below the limit.

```text
Time window: [---------- 60 seconds ----------]
Requests:     *    *   *         *  *   [NEW?]
              t-55 t-48 t-40     t-8 t-3  t-0
```

Algorithm: count requests where `timestamp > now - 60s` in the Redis sorted set. If `count >= 10`, reject with `429` and a `Retry-After` header. Otherwise, add the current timestamp to the set and let the request through. This avoids fixed-window boundary bursts because every decision uses the last rolling 60 seconds, not the current wall-clock minute.

For analytics, the MVP stores only `total_clicks` because it was scoped to skip raw click events. The production extension should store raw click events first and aggregate on read or through background rollups. Raw events cost more storage, but they allow questions the original product did not anticipate: referrer trends, day-over-day analysis, bot filtering, and corrections if parsing logic improves later.

## API Reference

| Method | Path | Description | Request Body | Response |
| --- | --- | --- | --- | --- |
| `POST` | `/api/shorten` | Create a short URL. Rate-limited by client IP. | `{ "original_url": "https://example.com" }` | `{ "short_code": "...", "short_url": "...", "original_url": "..." }` |
| `GET` | `/{short_code}` | Redirect to the original URL and increment total clicks. | None | `301` redirect |
| `GET` | `/api/urls?page=1&limit=20` | List short URLs for the dashboard. | None | `{ "items": [...], "page": 1, "limit": 20, "total": 3 }` |

## Tech Stack

| Component | Technology | Why |
| --- | --- | --- |
| API | FastAPI | Async-first Python framework with clean dependency injection and OpenAPI docs. |
| Persistence | SQLite + SQLAlchemy ORM | Zero external database setup while keeping production-like models and migrations-friendly structure. |
| Rate limiting | Redis sorted sets | Fast ordered timestamp storage with atomic-friendly operations and key expiry. |
| Dashboard | Jinja2 + vanilla JS | Simple deployable UI without a frontend build chain. |
| Runtime | Uvicorn | Lightweight ASGI server for FastAPI. |
| Packaging | Docker + docker-compose | Reproducible local app and Redis environment. |

## Getting Started

### Docker

```bash
docker-compose up --build
```

Open [http://localhost:8000](http://localhost:8000).

### Manual

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload
```

For manual runs, set `REDIS_URL=redis://localhost:6379/0` and start Redis locally.

## Project Structure

```text
shortlink/
├── app/
│   ├── main.py              # FastAPI app, dashboard route, lifespan setup
│   ├── models.py            # SQLAlchemy ShortURL model
│   ├── database.py          # Async SQLite engine, sessions, init_db
│   ├── schemas.py           # Pydantic request/response contracts
│   ├── rate_limiter.py      # Standalone Redis sliding window limiter
│   ├── routes/
│   │   └── shortener.py     # POST /api/shorten, GET /api/urls, GET /{short_code}
│   └── templates/
│       └── dashboard.html   # Single-page Jinja2 dashboard
├── docker-compose.yml       # App + Redis services
├── Dockerfile               # Multi-stage Python image
├── requirements.txt         # Runtime dependencies
└── README.md                # Product and systems-design documentation
```

## Running Tests

Tests were intentionally skipped for this MVP scope. The next test pass should add `pytest`, `pytest-asyncio`, `httpx.AsyncClient` with `ASGITransport`, in-memory SQLite, and `fakeredis` coverage for the limiter.

## Design Decisions

- Sliding window vs. token bucket: sliding windows give a precise rolling request count, which is easier to explain and verify for an interview-focused rate limiter. Token buckets are excellent for smoothing traffic, but allow short bursts by design.
- SQLite vs. PostgreSQL: SQLite keeps local setup lightweight and deterministic. PostgreSQL would be the natural production move for concurrent write volume, migrations, and richer analytics queries.
- `301` vs. `302` redirects: `301` tells clients and search engines the mapping is permanent. That can reduce repeated backend hits through caching, so high-fidelity analytics products often choose `302`; this MVP uses `301` because the prompt requested it and the behavior is clear.

## Standalone Rate Limiter Usage

```python
import redis.asyncio as redis
from app.rate_limiter import SlidingWindowRateLimiter

client = redis.from_url("redis://localhost:6379/0", decode_responses=True)
limiter = SlidingWindowRateLimiter(client, limit=10, window_seconds=60)

result = await limiter.allow("shorten:203.0.113.10")
if not result.allowed:
    print(f"Retry in {result.retry_after}s")
```

## Roadmap

- Add `click_events` storage with anonymized IP, referrer, timestamp, and parsed user agent.
- Add `/api/stats/{short_code}` with top referrers, browsers, and 30-day click trends.
- Add row expansion with Chart.js sparklines and delete support.
- Add automated tests for API behavior, aggregation, and rate limiting.

---

Built by [Your Name] · Part of an AI engineering portfolio
