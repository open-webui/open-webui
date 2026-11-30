import asyncio

from open_webui.utils.rate_limit import RateLimiter


def test_memory_fallback_counts_keys_case_insensitively(monkeypatch):
    monkeypatch.setattr(RateLimiter, '_current_bucket', lambda self: 100)
    limiter = RateLimiter(limit=1, window=60)

    assert asyncio.run(limiter.is_limited(None, 'User')) is False
    assert asyncio.run(limiter.is_limited(None, 'user')) is True


def test_memory_fallback_count_matches_redis_key_normalization(monkeypatch):
    monkeypatch.setattr(RateLimiter, '_current_bucket', lambda self: 100)
    limiter = RateLimiter(limit=5, window=60)

    asyncio.run(limiter.is_limited(None, 'MiXeD'))

    assert asyncio.run(limiter.get_count(None, 'mixed')) == 1
