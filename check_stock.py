import json
import os
import sys
import time
from datetime import datetime, timezone
import requests
from bs4 import BeautifulSoup

PRODUCT_URL = (
    "https://dl.flipkart.com/dl/casio-mrw-200h-1evdf-youth-analog-watch-men/"
    "p/itmf3zhctrhszrfw?pid=WATDB6KCH4WKUK9G&lid=LSTWATDB6KCH4WKUK9GWEBPVI"
    "&_refId=&_appId=CL"
)

TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]

CHECKS_PER_RUN = 5          # 5 checks x 3 minutes = covers a 15-minute window
WAIT_SECONDS = 180          # 3 minutes between checks

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-IN,en-GB;q=0.9,en-US;q=0.8,en;q=0.7",
    "Referer": "https://www.flipkart.com/",
}


def send_telegram_alert(message: str) -> None:
    api_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": message,
        "disable_web_page_preview": False,
    }
    resp = requests.post(api_url, json=payload, timeout=15)
    resp.raise_for_status()


def check_availability(session: requests.Session) -> tuple[bool, str]:
    resp = session.get(PRODUCT_URL, headers=HEADERS, timeout=20, allow_redirects=True)

    if resp.status_code != 200:
        return False, f"HTTP {resp.status_code} (possible temporary block)"

    soup = BeautifulSoup(resp.text, "html.parser")

    # 1. Primary check: JSON-LD structured data
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
            items = data if isinstance(data, list) else [data]
            for item in items:
                if item.get("@type") == "Product" and "offers" in item:
                    offers = item["offers"]
                    availability = (
                        offers.get("availability", "")
                        if isinstance(offers, dict)
                        else ""
                    )
                    if "InStock" in availability:
                        return True, "InStock (JSON-LD)"
                    if "OutOfStock" in availability:
                        return False, "OutOfStock (JSON-LD)"
        except (json.JSONDecodeError, AttributeError):
            continue

    # 2. Fallback check: visible page text
    page_text = soup.get_text(" ", strip=True).lower()
    out_of_stock_phrases = ("sold out", "currently unavailable", "coming soon", "notify me")
    in_stock_phrases = ("add to cart", "buy now")

    if any(phrase in page_text for phrase in out_of_stock_phrases):
        return False, "Out of stock (page text)"
    if any(phrase in page_text for phrase in in_stock_phrases):
        return True, "In stock (page text)"

    return False, "Unknown status (page structure or CAPTCHA)"


def main() -> None:
    session = requests.Session()

    for attempt in range(1, CHECKS_PER_RUN + 1):
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        try:
            available, status = check_availability(session)
            print(f"[{now}] Check {attempt}/{CHECKS_PER_RUN} - Status: {status}", flush=True)

            if available:
                alert = (
                    "IN STOCK: Casio MRW-200H-1EVDF Youth Analog Watch is available on Flipkart!\n\n"
                    f"Buy here: {PRODUCT_URL}"
                )
                send_telegram_alert(alert)
                print(f"[{now}] Telegram alert sent. Stopping this run.", flush=True)
                return

        except requests.RequestException as exc:
            print(f"[{now}] Check {attempt}/{CHECKS_PER_RUN} - Network error: {exc}", file=sys.stderr, flush=True)

        # Wait 3 minutes before the next check (skip sleeping after the final check)
        if attempt < CHECKS_PER_RUN:
            time.sleep(WAIT_SECONDS)


if __name__ == "__main__":
    main()
