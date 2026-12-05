# Word Rivals server

The backend for the Word Rivals app. It installs the game engine and API from PyPI
([`django-word-battle`](https://pypi.org/project/django-word-battle/), pinned in `requirements.txt`) and adds:
- **Accounts:** password, Google and GitHub sign-in, and the pages that email links open.
- **The game's public pages:** home, privacy policy, terms, and account deletion.

## Deploy on Render

1. Push this folder to its own GitHub repository.
2. In Render: **New → Blueprint**, then pick that repository. Render reads `render.yaml` and creates:
   - `word-rivals-api`: the web service (API and live matches).
   - `word-rivals-worker`: turn timers, matchmaking and tournament check-ins.
   - `word-rivals-db` (Postgres) and `word-rivals-redis` (Key Value).

   Everything runs in Frankfurt.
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

| Process | Command | Does |
|---|---|---|
| Web | `daphne … config.asgi:application` | REST API, WebSockets, web pages |
| Worker | `python manage.py wb_worker` | Turn timeouts, matchmaking, tournament starts and check-ins, webhook retries, daily challenge |
| On every deploy | `migrate` + `setup_game` | Database changes. On the first deploy only, it also sets up the dictionary, game modes and start words |

Celery isn't needed: bots and push notifications run inside the web process. If traffic grows, set `ASYNC_TASKS=1` and `BOT_EXECUTION=celery` and add Celery services.
