"""Read-only BookMyShow availability monitor.

This worker only loads the public event page and reads rendered text. It never
clicks booking controls or attempts to solve/access CAPTCHA-protected pages.
"""
from __future__ import annotations

import asyncio
import logging
import os
import sqlite3
import time
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

if TYPE_CHECKING:
    from playwright.async_api import Browser, Page

LOG = logging.getLogger("bookmyshow-monitor")
DEFAULT_URL = "https://in.bookmyshow.com/events/bengaluru-jatre-grand-finale-concert/et5s4zc8ye"


class Availability(str, Enum):
    OPEN = "open"
    SOLD_OUT = "sold_out"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class Settings:
    event_url: str = os.getenv("EVENT_URL", DEFAULT_URL)
    interval_seconds: int = int(os.getenv("CHECK_INTERVAL_SECONDS", "30"))
    database_path: str = os.getenv("DATABASE_PATH", "data/state.sqlite3")
    telegram_bot_token: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
    telegram_chat_id: str = os.getenv("TELEGRAM_CHAT_ID", "")
    navigation_timeout_ms: int = int(os.getenv("NAVIGATION_TIMEOUT_MS", "30000"))


def classify_availability(text: str, *, booking_control_seen: bool = False) -> Availability:
    """Classify page text conservatively; unknown/blocked pages are unavailable."""
    normalized = " ".join(text.lower().split())
    sold_out_markers = ("sold out", "housefull", "house full", "no tickets available")
    open_markers = ("book now", "buy tickets", "select seats", "proceed to pay")
    unavailable_markers = ("page not found", "event unavailable", "temporarily unavailable", "access denied", "captcha")
    if any(marker in normalized for marker in unavailable_markers):
        return Availability.UNAVAILABLE
    if any(marker in normalized for marker in sold_out_markers):
        return Availability.SOLD_OUT
    if booking_control_seen or any(marker in normalized for marker in open_markers):
        return Availability.OPEN
    return Availability.UNAVAILABLE


class StateStore:
    def __init__(self, path: str):
        self.path = path
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS monitor_state (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        self.db.commit()

    def get(self, key: str) -> str | None:
        row = self.db.execute("SELECT value FROM monitor_state WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def set(self, key: str, value: str) -> None:
        self.db.execute("INSERT INTO monitor_state(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
        self.db.commit()

    def close(self) -> None:
        self.db.close()


def send_telegram(settings: Settings, message: str) -> None:
    if not settings.telegram_bot_token or not settings.telegram_chat_id:
        raise RuntimeError("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be configured")
    endpoint = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
    body = urlencode({"chat_id": settings.telegram_chat_id, "text": message, "disable_web_page_preview": "true"}).encode()
    request = Request(endpoint, data=body, method="POST")
    with urlopen(request, timeout=15) as response:
        if response.status >= 300:
            raise RuntimeError(f"Telegram returned HTTP {response.status}")


async def inspect_page(page: Any, settings: Settings) -> Availability:
    await page.goto(settings.event_url, wait_until="domcontentloaded", timeout=settings.navigation_timeout_ms)
    await page.wait_for_timeout(1500)
    text = await page.locator("body").inner_text(timeout=10000)
    # Do not click. A visible booking label is only evidence for classification.
    booking_control_seen = await page.get_by_text("Book Now", exact=False).count() > 0
    return classify_availability(text, booking_control_seen=booking_control_seen)


async def run_once(browser: Any, settings: Settings, store: StateStore) -> Availability:
    page = await browser.new_page()
    try:
        status = await inspect_page(page, settings)
        previous = store.get("availability")
        store.set("availability", status.value)
        if status is Availability.OPEN and store.get("last_notified_status") != status.value:
            send_telegram(settings, f"BookMyShow booking appears OPEN:\n{settings.event_url}")
            store.set("last_notified_status", status.value)
            LOG.info("Booking opened; notification sent")
        elif status is not Availability.OPEN and store.get("last_notified_status") == Availability.OPEN.value:
            # Permit a future open transition to notify again after availability closes.
            store.set("last_notified_status", "")
        LOG.info("Availability=%s previous=%s", status.value, previous)
        return status
    finally:
        await page.close()


async def worker(settings: Settings) -> None:
    from playwright.async_api import async_playwright
    store = StateStore(settings.database_path)
    try:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            try:
                while True:
                    started = time.monotonic()
                    try:
                        await run_once(browser, settings, store)
                    except Exception:
                        LOG.exception("Check failed; retaining state and recovering on next cycle")
                    await asyncio.sleep(max(0, settings.interval_seconds - (time.monotonic() - started)))
            finally:
                await browser.close()
    finally:
        store.close()


def main() -> None:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(worker(Settings()))


if __name__ == "__main__":
    main()
