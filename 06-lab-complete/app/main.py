"""
Production AI Agent — Part 6 Final Project.

Đáp ứng đủ 12 tiêu chí production readiness:
  - Config từ biến môi trường (app/config.py)
  - Structured JSON logging
  - GET /health (liveness) và GET /ready (readiness kiểm tra Redis)
  - X-API-Key authentication (401)
  - Redis sliding-window rate limiting (429 + Retry-After)
  - Redis cost guard (402)
  - Graceful shutdown qua FastAPI lifespan (tương thích uvicorn SIGTERM)
"""
import json
import logging
import sys
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.auth import verify_api_key
from app.config import settings
from app.cost_guard import check_budget, record_cost
from app.rate_limiter import check_rate_limit
from app.redis_client import r as redis_conn, redis_healthy
from utils.mock_llm import ask as llm_ask


class JsonFormatter(logging.Formatter):
    """Định dạng mỗi dòng log của app thành 1 JSON object hợp lệ."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "env": settings.environment,
            "message": record.getMessage(),
        }
        extra = getattr(record, "extra_fields", None)
        if isinstance(extra, dict):
            payload.update(extra)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def _configure_logger() -> logging.Logger:
    log = logging.getLogger("production_agent")
    log.setLevel(getattr(logging, settings.log_level.upper(), logging.INFO))
    log.handlers.clear()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    log.addHandler(handler)
    log.propagate = False
    return log


logger = _configure_logger()
START_TIME = time.time()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Quản lý vòng đời startup và graceful shutdown."""
    logger.info(
        "agent_startup",
        extra={
            "extra_fields": {
                "event": "startup",
                "port": settings.port,
                "environment": settings.environment,
                "version": settings.app_version,
                "rate_limit_per_minute": settings.rate_limit_per_minute,
            }
        },
    )
    yield
    logger.info(
        "agent_shutdown_start",
        extra={"extra_fields": {"event": "shutdown", "status": "draining"}},
    )
    try:
        redis_conn.close()
    except Exception:
        pass
    logger.info(
        "agent_shutdown_complete",
        extra={"extra_fields": {"event": "shutdown", "status": "complete"}},
    )


app = FastAPI(
    title="Production AI Agent",
    version=settings.app_version,
    lifespan=lifespan,
    docs_url="/docs" if settings.environment != "production" else None,
)


@app.middleware("http")
async def request_logging_middleware(request: Request, call_next):
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        logger.exception(
            "unhandled_exception",
            extra={
                "extra_fields": {
                    "event": "error",
                    "method": request.method,
                    "path": request.url.path,
                    "status": 500,
                    "ms": duration_ms,
                }
            },
        )
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error"},
        )

    duration_ms = round((time.perf_counter() - started) * 1000, 2)
    logger.info(
        "http_request",
        extra={
            "extra_fields": {
                "event": "request",
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code,
                "ms": duration_ms,
            }
        },
    )
    return response


class AskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    user_id: Optional[str] = Field(default=None, max_length=128)


@app.get("/")
def root():
    return {
        "app": "Production AI Agent",
        "version": settings.app_version,
        "environment": settings.environment,
        "status": "running",
    }


@app.get("/health")
def health():
    """Liveness probe — luôn trả 200 khi process còn sống, không phụ thuộc Redis."""
    return {
        "status": "ok",
        "uptime_seconds": round(time.time() - START_TIME, 1),
        "environment": settings.environment,
        "version": settings.app_version,
    }


@app.get("/ready")
def ready():
    """Readiness probe — 200 khi Redis sẵn sàng, 503 khi mất kết nối Redis."""
    if not redis_healthy():
        logger.warning(
            "readiness_failed",
            extra={"extra_fields": {"event": "ready_check", "redis": "disconnected"}},
        )
        raise HTTPException(status_code=503, detail="Redis not available")
    return {"status": "ready", "redis": "connected"}


@app.post("/ask")
def ask(body: AskRequest, api_key: str = Depends(verify_api_key)):
    """Endpoint chính: Auth → Rate Limit → Cost Guard → LLM → Record Cost."""
    rate_info = check_rate_limit(api_key)
    check_budget()

    answer = llm_ask(body.question)

    input_tokens = max(1, len(body.question.split()) * 2)
    output_tokens = max(1, len(answer.split()) * 2)
    cost_usd = record_cost(input_tokens, output_tokens)

    logger.info(
        "agent_answered",
        extra={
            "extra_fields": {
                "event": "ask",
                "user_id": body.user_id,
                "question_len": len(body.question),
                "answer_len": len(answer),
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cost_usd": cost_usd,
                "requests_remaining": rate_info["remaining"],
            }
        },
    )

    return {
        "question": body.question,
        "answer": answer,
        "cost_usd": cost_usd,
        "requests_remaining": rate_info["remaining"],
    }
