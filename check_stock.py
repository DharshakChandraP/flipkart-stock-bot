import json
import os
import random
import sys
import time
from datetime import datetime, timezone
import requests
from bs4 import BeautifulSoup
from curl_cffi import requests as cffi_requests

# --- TRACKED PRODUCTS ---
PRODUCTS = [
    {
        "name": "Casio MRW-200H-1EVDF Watch",
        "url": "https://www.flipkart.com/casio-mrw-200h-1evdf-youth-analog-watch-men/p/itmf3zhctrhszrfw?pid=WATDB6KCH4WKUK9G&lid=LSTWATDB6KCH4WKUK9GWEBPVI",
    },
    {
        "name": "Casio AE-1200WHD-1AVDF Watch",
        "url": "https://www.flipkart.com/casio-ae-1200whd-1avdf-youth-digital-watch-men/p/itm170b0615f9472?pid=WATDJ5YXHRHZJFRY&lid=LSTWATDJ5YXHRHZJFRYJM76GD",
    },
]

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "")

CHECKS_PER_RUN = 3          # 3 checks x ~5 minutes = covers a 15-minute window
WAIT_SECONDS = 280          # ~4.5 to 5 minutes between checks

BROWSER_PROFILES = ["chrome124", "chrome120", "chrome116", "safari15_5"]

HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-IN,en-GB;q=0.9,en-US;q=0.8,en;q=0.7",
    "Referer": "https://www.flipkart.com/",
}


def send_telegram_alert(message: str) -> None:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return
    api_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": message,
        "disable_web_page_preview": False,
    }
    resp = requests.post(api_url, json=payload, timeout=15)
    resp.raise_for_status()


def send_ntfy_alert(name: str, url: str) -> None:
    if not NTFY_TOPIC:
        return
    resp = requests.post(
        f"https://ntfy.sh/{NTFY_TOPIC}",
        data=f"{name} is back in stock on Flipkart!".encode("utf-8"),
        headers={
            "Title": f"IN STOCK: {name}",
            "Priority": "urgent",
            "Tags": "rotating_light,watch",
            "Click": url,
            "Actions": f"view, Buy Now, {url}",
        },
        timeout=15,
    )
    resp.raise_for_status()


def create_session() -> cffi_requests.Session:
    profile = random.choice(BROWSER_PROFILES)
    session = cffi_requests.Session(impersonate=profile)
    try:
        session.get("https://www.flipkart.com/", headers=HEADERS, timeout=15)
        time.sleep(random.uniform(2, 5))
    except Exception:
        pass
    return session


def check_availability(session: cffi_requests.Session, url: str) -> tuple[bool, str]:
    resp = session.get(url, headers=HEADERS, timeout=20, allow_redirects=True)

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
    session = create_session()
    alerted_urls = set()

    for attempt in range(1, CHECKS_PER_RUN + 1):
        hit_rate_limit = False

        for product in PRODUCTS:
            name = product["name"]
            url = product["url"]

            if url in alerted_urls:
                continue

            now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
            try:
                available, status = check_availability(session, url)
                print(f"[{now}] Check {attempt}/{CHECKS_PER_RUN} | {name} - Status: {status}", flush=True)

                if "HTTP 429" in status or "HTTP 529" in status:
                    hit_rate_limit = True

                if available:
                    alert = f"IN STOCK: {name} is available!\n\nBuy here: {url}"
                    try:
                        send_telegram_alert(alert)
                        print(f"[{now}] Telegram alert sent for {name}.", flush=True)
                    except Exception as exc:
                        print(f"[{now}] Telegram error: {exc}", file=sys.stderr, flush=True)

                    try:
                        send_ntfy_alert(name, url)
                        print(f"[{now}] ntfy alert sent for {name}.", flush=True)
                    except Exception as exc:
                        print(f"[{now}] ntfy error: {exc}", file=sys.stderr, flush=True)

                    alerted_urls.add(url)

            except Exception as exc:
                print(f"[{now}] Check {attempt}/{CHECKS_PER_RUN} | {name} - Error: {exc}", file=sys.stderr, flush=True)

            time.sleep(random.uniform(10, 20))

        if len(alerted_urls) == len(PRODUCTS):
            print("All tracked products alerted. Stopping this run.", flush=True)
            return

        if attempt < CHECKS_PER_RUN:
            if hit_rate_limit:
                session = create_session()
            time.sleep(WAIT_SECONDS + random.randint(0, 20))


if __name__ == "__main__":
    main()
