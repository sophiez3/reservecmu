"""Basic (non-AI) recommender, used when the AI assistant can't answer: out of credits, rate limited, no key, or an error.
Understands a few things in plain text (group size, time, amenities, space type, quiet) and runs the normal search."""
import re
from datetime import date as Date, timedelta
from .search import SearchParams, fmt, search

AMENITY_WORDS = {"whiteboard": "whiteboard", "chalkboard": "chalkboard", "projector": "projector", "computer": "computers", "tv": "tv_display",
                 "display": "tv_display", "screen": "tv_display", "speaker": "speakers", "video": "video_conferencing", "zoom": "video_conferencing",
                 "outlet": "power_outlets", "accessible": "accessible", "mirror": "mirrored_wall"}
TYPE_WORDS = [(r"\b(?:gym|fitness|workout|yoga|dance)\b", "Fitness / Gym"), (r"\b(?:computer lab|lab)\b", "Computer Lab"), (r"\bclassroom\b", "Classroom"),
              (r"\blecture\b", "Lecture Hall"), (r"\b(?:conference|meeting room)\b", "Conference Room"), (r"\bstudio\b", "Studio"), (r"\bauditorium\b", "Auditorium")]
NEG = r"(?:not|except|excluding|exclude|avoid|outside|other than|anywhere but|besides)\s+(?:in\s+|at\s+|the\s+)?"

def _names(building: str):
    """"Baker Hall" -> ["baker hall", "baker"]"""
    low = building.lower(); parts = low.split()
    return [low] + ([" ".join(parts[:-1])] if len(parts) > 1 and parts[-1] in ("hall", "center", "quad", "institute") else [])

PERIODS = {"morning": 9 * 60, "noon": 12 * 60, "lunch": 12 * 60, "afternoon": 13 * 60, "evening": 17 * 60, "tonight": 19 * 60}

def parse(query: str, now_min: int, today: str, buildings=()):
    q, f, understood = query.lower(), {}, []
    t = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", q)
    rest = (q[:t.start()] + " " + q[t.end():]) if t else q
    n = re.search(r"\b(\d{1,3})\b", rest)
    if n and 1 <= int(n.group(1)) <= 500: f["min_capacity"] = int(n.group(1)); understood.append(f"{n.group(1)} or more people")
    start = None
    if t:
        start = (int(t.group(1)) % 12 + (12 if t.group(3) == "pm" else 0)) * 60 + int(t.group(2) or 0)
    elif re.search(r"\b(?:now|right now|asap)\b", q): start = now_min
    else:
        for word, m in PERIODS.items():
            if word in q: start = max(m, now_min) if "tomorrow" not in q else m; break
    for b in buildings:   # "not in Baker Hall" excludes it; "in Gates Hillman Center" requires it
        if any(re.search(NEG + re.escape(n) + r"\b", q) for n in _names(b)):
            f.setdefault("exclude_buildings", []).append(b); understood.append(f"not in {b}")
        elif "building" not in f and any(re.search(r"\b" + re.escape(n) + r"\b", q) for n in _names(b)):
            f["building"] = b; understood.append(f"in {b}")
    if "tomorrow" in q: f["date"] = (Date.fromisoformat(today) + timedelta(days=1)).isoformat(); understood.append("tomorrow")
    if "date" not in f and now_min >= 22 * 60 + 30 and (start is None or start == now_min):   # after hours: today has nothing left
        f["date"] = (Date.fromisoformat(today) + timedelta(days=1)).isoformat(); start = None; understood.append("tomorrow, since it’s late")
    elif start is None and "date" not in f:   # no time given for today: mean "free right now"
        start = now_min
    if start is not None and start < 23 * 60:
        f["start_time"], f["end_time"] = fmt(start), fmt(min(start + 60, 1439)); understood.append("right now" if start == now_min else f"around {f['start_time']}")
    amen = sorted({v for k, v in AMENITY_WORDS.items() if k in q})
    if amen: f["amenities"] = amen; understood.append(", ".join(a.replace("_", " ") for a in amen))
    for pat, name in TYPE_WORDS:
        if re.search(pat, q): f["space_types"] = [name]; understood.append(name.lower()); break
    if "silent" in q: f["noise_max"] = 1; understood.append("silent")
    elif re.search(r"\b(?:quiet|focus)\b", q): f["noise_max"] = 2; understood.append("quiet")
    if re.search(r"\b(?:group|team|collab\w*|project)\b", q): f["table_type"] = "collaborative"; understood.append("collaborative tables")
    return f, understood

def recommend_basic(conn, query: str, today: str, now_hhmm: str, affiliation=None, note: str = "") -> dict:
    now_min = int(now_hhmm[:2]) * 60 + int(now_hhmm[3:])
    f, understood = parse(query, now_min, today, [r[0] for r in conn.execute("SELECT DISTINCT building FROM spaces WHERE building IS NOT NULL")])
    steps = [("", f), ("the time", {k: v for k, v in f.items() if k not in ("start_time", "end_time")}),
             ("quiet and table preferences", {k: v for k, v in f.items() if k not in ("start_time", "end_time", "noise_max", "table_type")}),
             ("the amenities", {k: v for k, v in f.items() if k in ("min_capacity", "space_types", "date", "building", "exclude_buildings")})]
    trace, hits, relaxed = [], [], ""
    for name, flt in steps:
        def usable(h, flt=flt):   # needs free time still ahead (today) or any free time (another day)
            w = h["availability"]["free_windows"] or []
            return any(x.split("-")[1] > now_hhmm for x in w) if flt.get("date", today) == today else bool(w)
        hits = [h for h in search(conn, SearchParams(**flt, affiliation=affiliation, limit=30), today) if usable(h)][:3]
        trace.append({"filters": flt, "matches": len(hits)})
        if hits: relaxed = name; break
    recs = []
    for s in hits:
        bits = [f"seats up to {s['max_capacity']}"] + (["has " + ", ".join(a.replace("_", " ") for a in f["amenities"])] if f.get("amenities") and not relaxed.startswith(("the amen")) else [])
        w = [x.split("-") for x in (s["availability"]["free_windows"] or [])]
        is_today = f.get("date", today) == today
        cur = next((x for x in w if is_today and x[0] <= now_hhmm < x[1]), None); nxt = next((x for x in w if not is_today or x[0] > now_hhmm), None)
        bits.append(f"free {f['start_time']} to {f['end_time']}" if f.get("start_time") and not relaxed else
                    f"free until {cur[1]}" if cur else f"free from {nxt[0]} to {nxt[1]}" if nxt else "booked for the rest of today" if is_today else "booked all day")
        recs.append({"space": s, "reason": ", ".join(bits).capitalize() + "."})
    looked = ", ".join(understood) or "any space"
    summary = (f"{note} " if note else "") + (f"I used a simple search instead (looked for: {looked})."
              + (f" I had to loosen {relaxed}." if relaxed else "") if recs else
              f"I couldn’t find a free space that fits ({looked}). Try a different time, or browse under Choose.")
    return {"summary": summary.strip(), "recommendations": recs, "trace": trace, "fallback": True}
