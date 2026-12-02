"""AI recommender. The LLM never sees raw tables: it picks search filters via a tool, the server runs them against SQLite,
and every recommended space id is validated against what the tool actually returned (no invented rooms)."""
import asyncio, json, logging, re
import httpx
from pydantic import ValidationError
from . import config
from .search import SearchParams, search, AMENITIES

class ProviderError(Exception):
    """OpenRouter rejected or failed the request; message is safe to show (never contains the key)."""

def _error_obj(body):
    """Error payloads are {"error": {...}} (OpenRouter) or [{"error": {...}}] (Gemini); return the inner dict or None."""
    if isinstance(body, list) and body: body = body[0]
    return body.get("error") if isinstance(body, dict) else None

def _provider_msg(r):
    try:
        e = _error_obj(r.json())
        return str(e.get("message", e) if isinstance(e, dict) else e)[:200]
    except Exception: return (r.text or r.reason_phrase)[:200]

def llm_settings() -> dict:
    """Which model answers: Gemini (free, everyday testing) or OpenRouter (paid, demos). Chosen by LLM_PROVIDER."""
    p = config.LLM_PROVIDER or ("gemini" if config.GEMINI_API_KEY else "openrouter")
    if p == "gemini":
        # reasoning_effort keeps Gemini's built-in thinking short so it doesn't use up the reply budget
        return dict(name="Gemini", url=config.GEMINI_URL, key=config.GEMINI_API_KEY, model=config.GEMINI_MODEL,
                    max_tokens=config.GEMINI_MAX_TOKENS, headers={}, extra={"reasoning_effort": "low"}, fallback_model=config.GEMINI_FALLBACK_MODEL)
    return dict(name="OpenRouter", url=config.OPENROUTER_URL, key=config.OPENROUTER_API_KEY, model=config.OPENROUTER_MODEL,
                max_tokens=config.OPENROUTER_MAX_TOKENS, headers={"X-Title": "ReserveCMU"}, extra={}, fallback_model="")

TOOL = {"type": "function", "function": {
    "name": "search_spaces",
    "description": "Search CMU reservable spaces with live availability. Omit any filter the user did not ask for. Times are 24h HH:MM.",
    "parameters": {**SearchParams.model_json_schema(), "properties": {k: v for k, v in SearchParams.model_json_schema()["properties"].items() if k != "require_availability"}}}}

def system_prompt(today, now, dates):
    return f"""You are ReserveCMU's space recommender. Today is {today}, current time {now} (Pittsburgh).
Availability data exists only for these dates (with last-refreshed time): {', '.join(f'{d} (as of {t})' for d, t in dates.items()) or 'none'}. If the data is more than ~30 minutes old relative to now, say it may be slightly out of date. Spaces can be booked by others at any moment, so never promise a room is free; the user confirms in 25Live. Amenity values: {', '.join(AMENITIES)}.
Rules:
- ALWAYS call search_spaces before answering, even for vague requests (use few or no filters). Never use times after 23:00. If the time asked for has already passed today, say so and search from now instead.
- Call search_spaces to find candidates; never name a space that a tool call did not return. Refine and call again if results are empty or too broad.
- For "not in X", "except X" or "avoid X" use exclude_buildings (for example ["Baker Hall"]); use building only for "in X".
- Only filter on what the user stated. Map "quiet" to noise_max=2, "silent" to 1; "bright" to brightness_min=3.
- Noise, brightness and temperature are crowd-sourced and often missing. If a result lists a requested preference under unverified_preferences, say it is unconfirmed. Never claim a noise/brightness/temperature value that is null.
- table_type with source "derived_from_25live_layouts" is a guess; say so briefly if it matters.
- Printers are not tracked. If asked, say you cannot confirm printers.
- If the date has no availability data, say so rather than guessing.
- Reply with ONLY JSON: {{"summary": "<1-2 plain sentences>", "recommendations": [{{"space_id": <int>, "reason": "<one sentence, cite free window>"}}]}} with at most 3 items (0 if nothing fits)."""

log = logging.getLogger("uvicorn.error")

def _clean(args):
    """Models often send nulls or options we set ourselves (affiliation, limit); drop them instead of failing."""
    return {k: v for k, v in args.items() if v is not None and k not in ("require_availability", "affiliation", "limit")}

RETRIES, RETRY_DELAY = 2, 1.5   # brief overloads (HTTP 500/502/503/504) are retried; "high demand" spikes usually clear in seconds

async def _call(client, llm, msgs):
    """One chat call. Retries short overloads; if the model stays overloaded (or isn't found), tries the fallback model once."""
    models = [llm["model"]] + ([llm["fallback_model"]] if llm.get("fallback_model") and llm["fallback_model"] != llm["model"] else [])
    for model in models:
        for attempt in range(RETRIES + 1):
            r = await client.post(llm["url"], headers={"Authorization": f"Bearer {llm['key']}", **llm["headers"]},
                                  json={"model": model, "messages": msgs, "tools": [TOOL], "temperature": 0.2, "max_tokens": llm["max_tokens"], **llm["extra"]})
            if r.status_code in (500, 502, 503, 504) and attempt < RETRIES:
                await asyncio.sleep(RETRY_DELAY * (attempt + 1)); continue
            break
        if r.status_code not in (404, 429, 500, 502, 503, 504): return r   # success, or an error another model won't fix
        log.warning("%s %s on model %s%s", llm["name"], r.status_code, model, "; trying the fallback model" if model != models[-1] else "")
    return r

def _run_tool(conn, args, today, affiliation):
    try: p = SearchParams(**_clean(args), affiliation=affiliation)
    except (ValidationError, TypeError) as e: return {"error": f"bad arguments: {str(e)[:300]}"}
    return {"results": search(conn, p, today)}

async def recommend(conn, query, today, now, dates, affiliation=None, client=None, max_rounds=5):
    llm = llm_settings()
    if not llm["key"] and client is None: raise RuntimeError(f"No API key for {llm['name']} (set it in backend/.env)")
    msgs = [{"role": "system", "content": system_prompt(today, now, dates)}, {"role": "user", "content": query[:1000]}]
    seen, last_hits, trace, nudged, own = {}, [], [], False, client is None
    client = client or httpx.AsyncClient(timeout=45)
    try:
        for _ in range(max_rounds):
            r = await _call(client, llm, msgs)
            if r.status_code >= 400: raise ProviderError(f"{llm['name']} {r.status_code}: {_provider_msg(r)}")
            body = r.json()
            if _error_obj(body) is not None: raise ProviderError(f"{llm['name']}: " + str(_error_obj(body))[:200])
            m = body["choices"][0]["message"]
            if m.get("tool_calls"):
                msgs.append(m)
                for tc in m["tool_calls"]:
                    try: args = json.loads(tc["function"]["arguments"] or "{}")
                    except json.JSONDecodeError: args = {}
                    res = _run_tool(conn, args, today, affiliation)
                    hits = res.get("results", [])
                    for s in hits: seen[s["id"]] = s
                    if hits: last_hits = hits
                    trace.append({"filters": _clean(args), **({"matches": len(hits)} if "results" in res else {"error": res["error"]})})
                    msgs.append({"role": "tool", "tool_call_id": tc["id"], "content": json.dumps(res)})
                continue
            if not trace and not nudged:   # answered without searching: make it search first
                nudged = True; msgs += [m, {"role": "user", "content": "You must call search_spaces before answering. Search now, then reply with the JSON."}]
                continue
            out = _finalize(m.get("content") or "", seen, last_hits); out["trace"] = trace
            log.info("agent searches: %s | recommended: %d", trace, len(out["recommendations"]))
            return out
        log.info("agent searches (gave up): %s", trace)
        return {"summary": "I couldn’t narrow this down. Try adding a time or group size.", "recommendations": [], "trace": trace}
    finally:
        if own: await client.aclose()

def _finalize(text, seen, last_hits=()):
    mt = re.search(r"\{.*\}", text, re.S)
    try: data = json.loads(mt.group(0)) if mt else {}
    except json.JSONDecodeError: data = {}
    recs = []
    for x in data.get("recommendations", [])[:3]:
        try: s = seen.get(int(x.get("space_id")))      # ids can arrive as "123"
        except (TypeError, ValueError): continue
        if s: recs.append({"space": s, "reason": str(x.get("reason", ""))[:300]})   # still drops invented ids
    if not recs and last_hits:   # the search found rooms but the model listed none: show the top matches anyway
        recs = [{"space": h, "reason": "Matches your request and has free time today."} for h in last_hits[:3]]
        return {"summary": str(data.get("summary", ""))[:400] or "Here are the closest matches I found.", "recommendations": recs}
    return {"summary": str(data.get("summary", ""))[:400] or "Here’s what I found.", "recommendations": recs}
