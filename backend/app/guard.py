"""Protects the OpenRouter credit: answer cache, per-visitor and daily request limits.
In memory, so counts are per server instance (good enough for a demo; on Vercel each warm instance counts separately)."""
import time
from collections import defaultdict, deque
from . import config

_cache: dict = {}
_hits: dict = defaultdict(deque)
_day = {"d": None, "n": 0}

def reset() -> None:
    _cache.clear(); _hits.clear(); _day.update(d=None, n=0)

def cache_get(key):
    v = _cache.get(key)
    return v[1] if v and time.time() - v[0] < config.AI_CACHE_SECONDS else None

def cache_put(key, value) -> None:
    if len(_cache) > 200: _cache.clear()
    _cache[key] = (time.time(), value)

def allow(visitor: str, today: str) -> bool:
    """True if this visitor may trigger a (paid) AI call right now; counts it if so."""
    if _day["d"] != today: _day.update(d=today, n=0)
    if _day["n"] >= config.AI_DAILY_LIMIT: return False
    q, now = _hits[visitor], time.time()
    while q and now - q[0] > 3600: q.popleft()
    if len(q) >= config.AI_HOURLY_PER_VISITOR: return False
    q.append(now); _day["n"] += 1
    return True
