# Delivery Forecasting and Risk Tool

Design: [docs/delivery-tool-design.md](docs/delivery-tool-design.md)

## Local setup

```powershell
py -V:Astral/CPython3.12.14 -m venv .venv
.\.venv\Scripts\pip install -r requirements\dev.txt
copy .env.example .env
docker compose up -d
.\.venv\Scripts\python manage.py migrate
.\.venv\Scripts\python manage.py runserver
```

Tests: `.\.venv\Scripts\pytest`  ·  Lint: `.\.venv\Scripts\ruff check .`

## Google sign-in (Phase 1)

1. In Google Cloud, create an OAuth client (type: Web) with redirect URI
   `http://localhost:8000/accounts/google/login/callback/`.
2. Put `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` in `.env`.
3. Create the first owner, then sign in with that Google account:

```powershell
.\.venv\Scripts\python manage.py createfirstowner --email you@gmail.com --org "My Org" --team "My Team"
```

Further users are added from Settings, Members (invite by email).
