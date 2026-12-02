from dotenv import load_dotenv
load_dotenv()
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# On Vercel the deployment is read-only except /tmp, so the database is built there on first use.
# Locally the database is always backend/reservecmu.db, whatever folder you launch from.
DB_PATH = os.getenv("DB_PATH", "/tmp/reservecmu.db" if os.getenv("VERCEL") else str(BASE_DIR / "reservecmu.db"))
# DEMO_MODE (default ON for the demo version): whenever there is no real availability for today, the saved sample data
# (data/*.txt, originally 2026-11-14) is re-stamped as today and the next DEMO_DAYS-1 days, so the demo works on any date.
# Set DEMO_MODE=0 once real 25Live data is synced. Free times in demo mode are NOT real.
DEMO_MODE = os.getenv("DEMO_MODE", "1") == "1"
DEMO_DAYS = int(os.getenv("DEMO_DAYS", "3"))
# .strip(): a key pasted with a trailing space/newline makes httpx raise LocalProtocolError
# Which LLM answers the assistant: "gemini" (free tier, for everyday testing) or "openrouter" (paid, for demos).
# Empty = gemini when GEMINI_API_KEY is set, otherwise openrouter.
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "").strip().lower()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip()   # pick a Flash model that AI Studio lists with a free tier
GEMINI_FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "").strip()   # optional: a second Flash model to try when the first is overloaded or not found
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"   # Google's OpenAI-compatible endpoint
GEMINI_MAX_TOKENS = int(os.getenv("GEMINI_MAX_TOKENS", "4096"))   # Gemini 3 models always "think", and thinking counts toward this
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini").strip()  # any tool-calling model
OPENROUTER_MAX_TOKENS = int(os.getenv("OPENROUTER_MAX_TOKENS", "1000"))  # cap per call; without it OpenRouter reserves the model max and can fail with 402
# Protects your OpenRouter credit (per server instance). Repeated questions are served from a cache; over a limit, the basic search answers instead.
AI_CACHE_SECONDS = int(os.getenv("AI_CACHE_SECONDS", "600"))
AI_HOURLY_PER_VISITOR = int(os.getenv("AI_HOURLY_PER_VISITOR", "20"))
AI_DAILY_LIMIT = int(os.getenv("AI_DAILY_LIMIT", "300"))
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
# Deep link into 25Live. VERIFY this pattern against a real space page before launch.
LIVE25_SPACE_URL = os.getenv("LIVE25_SPACE_URL", "https://25live.collegenet.com/pro/cmu#!/home/space/{id}/detail")
TIMEZONE = os.getenv("TIMEZONE", "America/New_York")
CORS_ORIGINS = [o for o in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if o]
MIN_REPORTS = int(os.getenv("MIN_REPORTS", "3"))  # feedback reports needed before an attribute counts as "verified"

# --- 25Live sync / background refresh ---
REFRESH_ENABLED = os.getenv("REFRESH_ENABLED", "0") == "1"
AVAILABILITY_COOKIE = os.getenv("AVAILABILITY_COOKIE", "")      # only if the endpoints turn out to need a session
REFRESH_SECONDS = int(os.getenv("REFRESH_SECONDS", "600"))
REFRESH_DAYS = int(os.getenv("REFRESH_DAYS", "3"))               # today + next N-1 days
SCRAPER_UA = os.getenv("SCRAPER_UA", "ReserveCMU/0.1 (contact: you@andrew.cmu.edu)")
