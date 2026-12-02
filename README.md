# ReserveCMU

    reservecmu/
      backend/    FastAPI + SQLite + AI recommender (port 8000)
      frontend/   React + Vite site (port 5173; calls /api, which Vite forwards to the backend)

## Run it (two terminals)

Backend:

    cd backend
    python -m venv .venv
    source .venv/Scripts/activate          # Git Bash on Windows (macOS/Linux: source .venv/bin/activate)
    pip install -r requirements.txt
    cp .env.example .env                   # then edit .env (see below)
    python -m app.ingest data/raw_pages.txt data/availability.txt --demo-today
    python -m uvicorn app.main:app --reload

Frontend:

    cd frontend
    npm install
    npm run dev                            # open http://localhost:5173

## backend/.env

    OPENROUTER_API_KEY=sk-or-v1-...        # enables the assistant
    OPENROUTER_MAX_TOKENS=1000             # fixes "OpenRouter 402 ... fewer max_tokens"
    DEMO_MODE=1                            # default ON: sample data is stamped as today + next 2 days, so the demo works on any date; set 0 for real data

Restart the backend after any `.env` change. This is the demo version: unless `DEMO_MODE=0`, the saved sample availability (originally Nov 14) is stamped onto today and the next two days automatically, every day, with no setup. The free times are not real, and the UI shows a banner saying so. Set `DEMO_MODE=0` once real 25Live data is synced (`python -m app.sync`).

## When something is wrong

    cd backend && python -m app.doctor     # prints the problem and the fix

Backend tests: `cd backend && pytest`. See backend/README.md for the 25Live sync.
