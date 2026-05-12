#!/usr/bin/env python3
"""Scrape HVAC contractor listings from Google Maps via the Places API (New).

For each business returned by a Places text search, the script also tries to
extract a contact email by fetching the business website's homepage and a few
common contact-page paths. Results are written incrementally to a CSV file.
"""

from __future__ import annotations

import argparse
import csv
import os
import re
import sys
import time
from typing import Iterable
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

PLACES_SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
FIELD_MASK = ",".join(
    [
        "places.id",
        "places.displayName",
        "places.formattedAddress",
        "places.nationalPhoneNumber",
        "places.internationalPhoneNumber",
        "places.websiteUri",
        "nextPageToken",
    ]
)

CONTACT_PATHS = ["", "/contact", "/contact-us", "/contact.html", "/about", "/about-us"]
EMAIL_REGEX = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
EMAIL_DOMAIN_BLOCKLIST = {
    "sentry.io",
    "wixpress.com",
    "wix.com",
    "example.com",
    "domain.com",
    "email.com",
    "gmail.png",
    "godaddy.com",
}
EMAIL_LOCAL_BLOCKLIST_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp")
BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

CSV_FIELDS = ["name", "phone", "email", "website", "address", "place_id"]


def search_places(api_key: str, query: str, max_results: int) -> list[dict]:
    """Page through Places API text search until max_results or exhaustion."""
    results: list[dict] = []
    page_token: str | None = None

    while len(results) < max_results:
        body: dict = {"textQuery": query, "pageSize": min(20, max_results - len(results))}
        if page_token:
            body["pageToken"] = page_token

        headers = {
            "Content-Type": "application/json",
            "X-Goog-Api-Key": api_key,
            "X-Goog-FieldMask": FIELD_MASK,
        }
        resp = requests.post(PLACES_SEARCH_URL, json=body, headers=headers, timeout=30)
        if resp.status_code != 200:
            raise SystemExit(
                f"Places API error {resp.status_code}: {resp.text[:500]}"
            )
        data = resp.json()
        page = data.get("places", []) or []
        results.extend(page)

        page_token = data.get("nextPageToken")
        if not page_token or not page:
            break
        # Google requires a brief delay before nextPageToken becomes valid.
        time.sleep(2)

    return results[:max_results]


@retry(
    reraise=True,
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=8),
    retry=retry_if_exception_type(requests.RequestException),
)
def fetch_url(url: str) -> str | None:
    resp = requests.get(url, headers=BROWSER_HEADERS, timeout=10, allow_redirects=True)
    if resp.status_code >= 400:
        return None
    ctype = resp.headers.get("Content-Type", "")
    if "html" not in ctype and "text" not in ctype:
        return None
    return resp.text


def _is_plausible_email(addr: str) -> bool:
    addr = addr.lower()
    local, _, domain = addr.partition("@")
    if not local or not domain:
        return False
    if domain in EMAIL_DOMAIN_BLOCKLIST:
        return False
    if local.endswith(EMAIL_LOCAL_BLOCKLIST_SUFFIXES):
        return False
    # Strip stray trailing punctuation that regex sometimes captures.
    if addr.endswith((".", ",", ";")):
        return False
    return True


def extract_emails_from_html(html: str) -> set[str]:
    found: set[str] = set()
    soup = BeautifulSoup(html, "html.parser")
    for a in soup.select('a[href^="mailto:"]'):
        href = a.get("href", "")
        addr = href[len("mailto:") :].split("?", 1)[0].strip()
        if addr:
            found.add(addr.lower())
    for match in EMAIL_REGEX.findall(html):
        found.add(match.lower())
    return {e for e in found if _is_plausible_email(e)}


def find_emails_for_site(website: str, max_emails: int = 3) -> list[str]:
    """Fetch homepage + common contact pages and return up to max_emails emails."""
    parsed = urlparse(website)
    if not parsed.scheme:
        website = "http://" + website
        parsed = urlparse(website)
    site_domain = parsed.netloc.lower().lstrip("www.")

    collected: set[str] = set()
    for path in CONTACT_PATHS:
        url = urljoin(website, path) if path else website
        try:
            html = fetch_url(url)
        except requests.RequestException:
            continue
        if not html:
            continue
        collected.update(extract_emails_from_html(html))
        if len(collected) >= max_emails * 2:
            break

    if not collected:
        return []

    def score(addr: str) -> tuple[int, int]:
        domain = addr.split("@", 1)[1]
        same_site = 0 if site_domain and domain.endswith(site_domain) else 1
        return (same_site, len(addr))

    return sorted(collected, key=score)[:max_emails]


def row_for_place(place: dict) -> dict:
    name = (place.get("displayName") or {}).get("text", "")
    phone = place.get("nationalPhoneNumber") or place.get("internationalPhoneNumber") or ""
    website = place.get("websiteUri", "")
    address = place.get("formattedAddress", "")
    place_id = place.get("id", "")
    return {
        "name": name,
        "phone": phone,
        "email": "",
        "website": website,
        "address": address,
        "place_id": place_id,
    }


def write_rows(output: str, rows: Iterable[dict]) -> None:
    with open(output, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--query", default="HVAC contractor", help="Search keywords")
    parser.add_argument("--location", default="Vancouver, WA", help="City / region")
    parser.add_argument(
        "--output", default="hvac_vancouver_wa.csv", help="Output CSV path"
    )
    parser.add_argument(
        "--max-results",
        type=int,
        default=60,
        help="Max places to fetch (Places text search caps around 60)",
    )
    return parser.parse_args()


def main() -> int:
    load_dotenv()
    api_key = os.environ.get("GOOGLE_PLACES_API_KEY")
    if not api_key:
        print(
            "ERROR: GOOGLE_PLACES_API_KEY is not set. Copy .env.example to .env "
            "and add your key, or export the variable in your shell.",
            file=sys.stderr,
        )
        return 1

    args = parse_args()
    full_query = f"{args.query} in {args.location}"
    print(f"Searching Places API for: {full_query!r} (max {args.max_results})")

    places = search_places(api_key, full_query, args.max_results)
    print(f"Got {len(places)} places. Looking up emails...")

    rows: list[dict] = []
    for i, place in enumerate(places, start=1):
        row = row_for_place(place)
        emails: list[str] = []
        if row["website"]:
            try:
                emails = find_emails_for_site(row["website"])
            except Exception as exc:
                print(f"  ! email lookup failed for {row['website']}: {exc}")
        row["email"] = ";".join(emails)

        rows.append(row)
        write_rows(args.output, rows)

        phone_mark = "yes" if row["phone"] else "no"
        site_mark = "yes" if row["website"] else "no"
        print(
            f"[{i}/{len(places)}] {row['name'] or '<no name>'} "
            f"— phone:{phone_mark} site:{site_mark} emails:{len(emails)}"
        )

    with_phone = sum(1 for r in rows if r["phone"])
    with_site = sum(1 for r in rows if r["website"])
    with_email = sum(1 for r in rows if r["email"])
    print(
        f"\nDone. Wrote {len(rows)} rows to {args.output} "
        f"(phone: {with_phone}, website: {with_site}, email: {with_email})."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
