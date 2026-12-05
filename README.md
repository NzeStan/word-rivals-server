# Word Rivals server

The backend for the Word Rivals app. It installs the game engine and API from PyPI
([`django-word-battle`](https://pypi.org/project/django-word-battle/), pinned in `requirements.txt`) and adds:
- **Accounts:** password, Google and GitHub sign-in, and the pages that email links open.
- **The game's public pages:** home, privacy policy, terms, and account deletion.

## Deploy on Render

1. Push this folder to its own GitHub repository.
2. In Render: **New → Blueprint**, then pick that repository. Render reads `render.yaml` and creates two things, both in Frankfurt:
   - `word-rivals-api`: the web service. It handles the API and live matches, and also runs the game's timers, matchmaking and tournaments.
   - `word-rivals-db`: Postgres.
3. Render asks for the values marked `sync: false`. Fill in at least `OPERATOR_NAME` (your name, as shown on the privacy policy) and `SUPPORT_EMAIL`. Leave the rest empty for now.
4. The first deploy installs packages, sets up the database and rates the start words, which takes a few minutes. When it's live, open:
   - `https://word-rivals-api.onrender.com/api/v1/health/ready/`: should say `"status": "ok"`
   - `https://word-rivals-api.onrender.com/privacy`: your privacy policy, for the Play Console

**If Render gave the web service a different address** (the name was taken): put the real address in `PUBLIC_URL` (Environment group `word-rivals-shared`). Also send it to whoever updates the app: it's in `src/config/app.ts`, `src/config/links.ts` and `eas.json`.

**Admin:** open the web service's **Shell** tab and run `python manage.py createsuperuser`, then sign in at `/admin/`.

## Optional settings (Render → service → Environment)

| To turn on | Set |
|---|---|
| Real emails (password reset, verify email) | `EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend`, `EMAIL_HOST`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL` |
| Google sign-in | `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`. Redirect URI: `<PUBLIC_URL>/api/v1/auth/social/google/callback/` |
| GitHub sign-in | `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`. Callback: `<PUBLIC_URL>/api/v1/auth/social/github/callback/` |
| Your own domain | Add it under the web service's **Custom Domains**, then set `PUBLIC_URL` to it |

Every setting the server understands is listed in `config/settings.py`.

## Upgrading the game engine

Change the version in `requirements.txt` (e.g. `django-word-battle[all]==0.2.1`) and push. Render rebuilds, and the pre-deploy step runs any new migrations.

## Running it locally

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
set DEBUG=1
set DATABASE_URL=postgres://user:pass@localhost:5432/word_rivals
set REDIS_URL=redis://localhost:6379/0
python manage.py migrate
python manage.py setup_game
python -m daphne -p 8000 config.asgi:application
```

Run `python manage.py wb_worker` in a second terminal for timers and matchmaking.

## How it runs

| Part | What it does |
|---|---|
| **Web service** (`daphne … config.asgi:application`) | REST API, WebSockets and web pages. With `RUN_SCHEDULER_IN_WEB=1` it also runs, every second, what a worker would: turn timeouts, matchmaking, tournament starts and check-ins, webhook retries and the daily challenge. |
| **Redis** | Not used yet. Without it, the cache and live-match messages stay in the web process's memory, so the web service must run as **one** instance. |
| **On every deploy** (`migrate` + `setup_game`) | Applies database changes. On the first deploy only, it also sets up the dictionary, game modes and start words. |

Bots and push notifications run inside the web process, so Celery isn't needed.

## Growing later

When one instance isn't enough:
1. **Add Redis:** create a Render Key Value instance (same region) and set `REDIS_HOST` and `REDIS_PORT` on the web service. The cache and live-match messages switch to Redis automatically.
2. **Add a worker:** create a Background Worker with the same environment and start command `python manage.py wb_worker`. Set `RUN_SCHEDULER_IN_WEB=0` on the web service, so the jobs run in exactly one place.
3. **Raise `numInstances`** on the web service.

No code changes are needed for any of this.
