"""
Rate limiting (tiêu chí 7) — Sliding window 60 giây lưu bằng Redis Sorted Set.
"""
import time
import uuid

from fastapi import HTTPException
from redis.exceptions import RedisError

from app.config import settings
from app.redis_client import r

WINDOW_SECONDS = 60

# Atomic sliding-window check + add in Redis to avoid race conditions across workers.
_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]

redis.call('ZREMRANGEBYSCORE', key, 0, now - window)
local count = redis.call('ZCARD', key)
if count >= limit then
    local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    local retry_after = window
    if oldest[2] then
        retry_after = math.max(1, math.ceil(tonumber(oldest[2]) + window - now))
    end
    return {0, count, retry_after}
end

redis.call('ZADD', key, now, member)
redis.call('EXPIRE', key, window + 5)
return {1, count + 1, 0}
"""


def check_rate_limit(key: str) -> dict:
    """Kiểm tra và ghi nhận request theo sliding window 60s trong Redis."""
    limit = settings.rate_limit_per_minute
    redis_key = f"ratelimit:{key}"
    now = time.time()
    member = f"{now}:{uuid.uuid4().hex}"

    try:
        allowed, count, retry_after = r.eval(
            _SLIDING_WINDOW_LUA,
            1,
            redis_key,
            now,
            WINDOW_SECONDS,
            limit,
            member,
        )
    except RedisError:
        raise HTTPException(
            status_code=503,
            detail="Rate limiter backend (Redis) unavailable",
        )

    if not int(allowed):
        retry = str(max(1, int(retry_after)))
        raise HTTPException(
            status_code=429,
            detail={
                "error": "Rate limit exceeded",
                "limit": limit,
                "window_seconds": WINDOW_SECONDS,
                "retry_after_seconds": int(retry),
            },
            headers={
                "Retry-After": retry,
                "X-RateLimit-Limit": str(limit),
                "X-RateLimit-Remaining": "0",
            },
        )

    return {
        "limit": limit,
        "remaining": max(0, limit - int(count)),
    }
