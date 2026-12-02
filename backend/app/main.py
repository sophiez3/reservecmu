import asyncio, logging
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated, Literal, Optional
from zoneinfo import ZoneInfo
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from . import agent, config, db, fallback, guard, refresh
from .search import AMENITIES, SearchParams, search

@asynccontextmanager
async def lifespan(_):
    try:
        c = db.connect(); log.info("database %s: %d spaces, availability dates %s", config.DB_PATH, c.execute("SELECT COUNT(*) FROM spaces").fetchone()[0], [r[0] for r in c.execute("SELECT date FROM availability_dates")]); c.close()
    except Exception as e: log.warning("database not ready yet: %s", e)
    task = asyncio.create_task(refresh.loop()) if config.REFRESH_ENABLED else None
    yield
    if task: task.cancel()

class StripApiPrefix:
    """Vercel routes /api/* to this service. Accept /api/meta as /meta so routes match either way."""
    def __init__(self, app): self.app = app
    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and (scope["path"] == "/api" or scope["path"].startswith("/api/")):
            scope = dict(scope, path=scope["path"][4:] or "/")
        await self.app(scope, receive, send)

log = logging.getLogger("uvicorn.error")
app = FastAPI(title="ReserveCMU API", lifespan=lifespan)
app.add_middleware(StripApiPrefix)
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["GET", "POST"], allow_headers=["*"])
Db = Annotated[object, Depends(db.get_db)]

def now_local(): return datetime.now(ZoneInfo(config.TIMEZONE))

@app.get("/health")
def health(): return {"ok": True}

@app.get("/meta")
def meta(conn: Db):
    q = lambda s: [r[0] for r in conn.execute(s)]
    today = now_local().date().isoformat()
    return {"availability_dates": q("SELECT date FROM availability_dates"),
            "ai": {k: agent.llm_settings()[k] for k in ("name", "model")}, "demo_mode": config.DEMO_MODE, "demo_days": config.DEMO_DAYS if config.DEMO_MODE else 0, "today": today,
            "has_current_data": bool(conn.execute("SELECT 1 FROM availability_dates WHERE date>=?", (today,)).fetchone()),
            "availability_as_of": {r[0]: r[1] for r in conn.execute("SELECT date, fetched_at FROM availability_dates")},
            "refresh": refresh.status | {"enabled": config.REFRESH_ENABLED, "interval_seconds": config.REFRESH_SECONDS}, "space_types": q("SELECT DISTINCT space_type FROM spaces ORDER BY 1"),
            "buildings": q("SELECT DISTINCT building FROM spaces ORDER BY 1"), "amenities": AMENITIES,
            "affiliations": q("SELECT DISTINCT restricted_to FROM spaces WHERE restricted_to IS NOT NULL"),
            "counts": {"spaces": q("SELECT COUNT(*) FROM spaces")[0], "with_availability": q("SELECT COUNT(*) FROM spaces WHERE has_availability=1")[0]}}

@app.get("/spaces")
def list_spaces(conn: Db, p: Annotated[SearchParams, Query()]):
    return search(conn, p, now_local().date().isoformat())

@app.get("/spaces/{space_id}")
def get_space(space_id: int, conn: Db):
    res = [s for s in search(conn, SearchParams(require_availability=False, limit=200, affiliation=None), now_local().date().isoformat()) if s["id"] == space_id]
    if not res:  # may be affiliate-restricted or unknown
        r = conn.execute("SELECT restricted_to FROM spaces WHERE id=?", (space_id,)).fetchone()
        if r is None: raise HTTPException(404, "space not found")
        raise HTTPException(403, f"restricted to {r['restricted_to']} affiliates")
    return res[0]

class AgentIn(BaseModel):
    query: str = Field(min_length=3, max_length=1000)
    affiliation: Optional[str] = None

def _why(e: Exception) -> str:
    t = str(e)
    if "402" in t: return "The AI assistant is out of credits right now."
    if "429" in t: return "The AI assistant is busy right now."
    if isinstance(e, RuntimeError): return "The AI assistant isn’t switched on yet."          # no key configured
    if any(x in t for x in ("401", "403", "API key not valid")): return "The AI assistant’s API key was rejected."
    return "The AI assistant is unavailable right now."

@app.post("/agent/recommend")
async def recommend(body: AgentIn, request: Request, conn: Db):
    n = now_local(); today, now = n.date().isoformat(), n.strftime("%H:%M")
    dates = {r[0]: r[1] for r in conn.execute("SELECT date, fetched_at FROM availability_dates")}
    if not any(d >= today for d in dates):   # nothing for today or later: say so instead of "nothing matched"
        latest = f" (the newest data is for {max(dates)})" if dates else ""
        return {"summary": f"Availability for today hasn’t been loaded yet{latest}, so I can’t tell what’s free right now. Please check back soon, or look in 25Live directly.", "recommendations": []}
    key = (body.query.strip().lower(), body.affiliation or "", today)
    if (hit := guard.cache_get(key)) is not None: return hit           # same question again: free
    visitor = (request.headers.get("x-forwarded-for", "").split(",")[0].strip()) or (request.client.host if request.client else "unknown")
    if not guard.allow(visitor, today):
        return fallback.recommend_basic(conn, body.query, today, now, body.affiliation, "The AI assistant has reached its usage limit for now.")
    try:
        out = await agent.recommend(conn, body.query, today, now, dates, body.affiliation)
        guard.cache_put(key, out); return out
    except Exception as e:   # out of credits, rate limited, no key, network error: still give a useful answer
        log.error("agent unavailable, using basic search: %s", e)
        return fallback.recommend_basic(conn, body.query, today, now, body.affiliation, _why(e))

class FeedbackIn(BaseModel):
    space_id: int
    noise: Optional[int] = Field(None, ge=1, le=3)
    brightness: Optional[int] = Field(None, ge=1, le=3)
    temperature: Optional[int] = Field(None, ge=1, le=3)

@app.post("/feedback", status_code=201)
def feedback(body: FeedbackIn, conn: Db):
    if not conn.execute("SELECT 1 FROM spaces WHERE id=?", (body.space_id,)).fetchone(): raise HTTPException(404, "space not found")
    if body.noise is body.brightness is body.temperature is None: raise HTTPException(422, "provide at least one rating")
    conn.execute("INSERT INTO feedback(space_id,noise,brightness,temperature) VALUES(?,?,?,?)", (body.space_id, body.noise, body.brightness, body.temperature))
    conn.commit()
    return {"ok": True}
