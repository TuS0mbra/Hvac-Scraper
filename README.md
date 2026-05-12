# HVAC Contractor Scraper — Vancouver, WA

A small Python script that pulls HVAC contractor listings (business name, phone,
website, address) from Google Maps via the official **Places API (New)** and
writes them to a CSV. For each business with a website, it also fetches the
homepage and a few common contact-page paths to extract a contact email.

## Output

CSV columns: `name, phone, email, website, address, place_id`

The file is written incrementally, so a crash or `Ctrl-C` mid-run still leaves
the rows processed so far on disk.

## Setup

### 1. Prerequisites

- Python 3.9+
- A Google Cloud project with billing enabled (the Places API has a recurring
  free monthly credit that easily covers a single Vancouver scrape)

### 2. Get a Google Places API key

1. Open <https://console.cloud.google.com/> and create or select a project.
2. Go to **APIs & Services → Library** and enable **Places API (New)**.
3. Go to **APIs & Services → Credentials → Create credentials → API key**.
4. Edit the key and restrict it to the **Places API (New)** for safety.

### 3. Install the script

```bash
git clone <this-repo> Hvac-Scraper
cd Hvac-Scraper

python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate

pip install -r requirements.txt

cp .env.example .env                # then edit .env and paste your key
```

`.env` should look like:

```
GOOGLE_PLACES_API_KEY=AIzaSy...your_real_key...
```

## Run

Default — Vancouver, WA, up to 60 results, writes `hvac_vancouver_wa.csv`:

```bash
python scrape_hvac.py
```

Custom query / location / output file:

```bash
python scrape_hvac.py \
    --query "heating and cooling" \
    --location "Vancouver, WA" \
    --output heating_cooling.csv \
    --max-results 40
```

CLI options:

| Flag | Default | Meaning |
| ---- | ------- | ------- |
| `--query` | `HVAC contractor` | Search keywords |
| `--location` | `Vancouver, WA` | City / region appended as `"<query> in <location>"` |
| `--output` | `hvac_vancouver_wa.csv` | Output CSV path |
| `--max-results` | `60` | Hard cap on number of places fetched |

## Notes & limitations

- **Result cap.** The Places API text-search endpoint returns at most ~60
  results per query (3 pages of 20). To get broader coverage of Vancouver,
  re-run with different queries (e.g. `"heating and cooling"`,
  `"air conditioning repair"`, `"furnace repair"`) into different output files
  and merge.
- **Emails are best-effort.** Many contractors only expose a contact form, not
  an email address. When no email is found the column is left blank. The
  script blocks obvious junk addresses (Wix/Sentry placeholders, image
  filenames that happen to match the email regex) and prefers addresses whose
  domain matches the business website.
- **Cost.** Both Text Search and the field mask used here are billed per
  request. A single Vancouver run is typically a few cents and well within the
  free monthly credit, but check current Google pricing if you scale up.
- **Terms of service.** This uses the official Places API, not browser
  scraping of `maps.google.com`, so it's the ToS-compliant path.
