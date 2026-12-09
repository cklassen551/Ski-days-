# Ski Days

**👉 Open the app: https://cklassen551.github.io/Ski-days-/**

(This page is the app's code. To use Ski Days, tap the link above.)

A small installable web app (PWA) for logging ski days, tracking a season and checking the snow at
hills in the Canadian Rockies and BC. It is a single static page served by GitHub Pages; there is no
build step and no server.

## What's here

| Path | What it is |
| --- | --- |
| `index.html` | The whole app: markup, styles and script in one file. Your ski days are stored in the browser (localStorage). |
| `sw.js` | Service worker so the app opens offline with the last snow and weather it saw. |
| `manifest.webmanifest`, `icons/`, `images/` | Install metadata and artwork. |
| `snow-report.json` | Official hill snow reports, refreshed hourly by a GitHub Action. |
| `garmin/` | Optional Garmin import, written by a GitHub Action. Activity data is encrypted; only `status.json` is plain. |
| `scripts/scrape_snow.py` | Reads the hill reports (standard library only). |
| `scripts/garmin_sync.py` | Fetches Garmin ski activities and encrypts them. |
| `tests/` | Scraper tests (with saved HTML fixtures), a page smoke test and a service-worker check. |

## Automations

- **Snow reports** (`.github/workflows/snow-reports.yml`, hourly): runs the scraper and commits
  `snow-report.json` only when the hill data changes. If a hill's page can't be read or gives
  implausible numbers, its last good report is kept and marked `stale`; the app then shows
  "report may be out of date". The run fails (and GitHub emails you) if every hill fails or a
  hill stays stale for more than 48 hours. That check fails only the 8 am run, so you get at most one email a day.
- **Garmin sync** (`.github/workflows/garmin-sync.yml`, twice a day): needs the `GARMIN_API_KEY`
  and `GARMIN_PASSPHRASE` repository secrets; see the top of `scripts/garmin_sync.py`.
- **Check** (`.github/workflows/check.yml`, on code pushes and pull requests): runs the tests below.

## Running locally

```sh
python3 -m http.server 8000      # then open http://localhost:8000/
```

Tests:

```sh
python3 -m pytest tests          # scraper parsing, sanity checks, stale handling (offline)
node tests/check_sw_shell.js     # every file in sw.js SHELL exists
node tests/smoke.js              # loads the page in headless Chromium; needs the playwright package
```

Refresh the snow report by hand with `python3 scripts/scrape_snow.py snow-report.json`.

When you change `index.html` or any other file the service worker caches, bump `CACHE` in `sw.js`
(e.g. `skidays-v2` to `skidays-v3`) so installed copies pick up the new version.
