# BookMyShow availability monitor

This is a read-only Python/Playwright worker for the Bengaluru Jatre Grand Finale Concert page. It polls every 30 seconds, classifies the rendered page as `open`, `sold_out`, or `unavailable`, and sends one Telegram alert when the state transitions into `open`. State is stored in SQLite so restarts do not repeatedly notify while booking remains open.

The monitor never clicks booking controls, purchases tickets, solves CAPTCHA, or attempts to bypass access restrictions. A CAPTCHA/access-denied page is classified as unavailable.

## Local run

```powershell
cd bookmyshow-monitor
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install chromium
$env:TELEGRAM_BOT_TOKEN = "123456:secret"
$env:TELEGRAM_CHAT_ID = "123456789"
python monitor.py
```

Run tests with `pytest -q`. Override `EVENT_URL`, `CHECK_INTERVAL_SECONDS`, `DATABASE_PATH`, `NAVIGATION_TIMEOUT_MS`, or `LOG_LEVEL` as needed. Do not commit Telegram secrets.

## Render deployment

1. Push this directory to a Git repository and create a Render Background Worker from it.
2. Render can use the included `render.yaml`; otherwise use build command `pip install -r requirements.txt && playwright install --with-deps chromium` and start command `python monitor.py`.
3. Add `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` as secret environment variables.
4. Attach a persistent Render disk mounted at `/opt/render/project/src/data`; the included manifest does this and stores `state.sqlite3` there.
5. Deploy and inspect worker logs. Create the Telegram bot with BotFather, send it a message first, and obtain the chat ID before deployment.

The worker is continuous after deployment and does not depend on this Codex session. Render worker restarts recover automatically; the last known state remains on the persistent disk. If Telegram delivery fails, the cycle is logged as an error and the next cycle retries; notification state is only marked after a successful send.

## Operational notes

BookMyShow can change its markup or present region/session-dependent pages. The classifier is intentionally conservative. Review logs after deployment and update marker strings if the public page's wording changes. Respect BookMyShow terms, robots/access policies, and reasonable polling limits.
