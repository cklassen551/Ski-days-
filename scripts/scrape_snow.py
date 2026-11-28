#!/usr/bin/env python3
"""Read official, resort-reported snow numbers for Ski Days and save them as snow-report.json.

Source: OnTheSnow ski report pages, which republish each resort's own daily report.
Runs hourly from .github/workflows/snow-reports.yml. Standard library only.

Sanity guard: each hill's numbers are range-checked. A hill that can't be read, or reads as
nonsense, keeps its previous good values and is marked "stale" (with "stale_since" and "error").
Once a day (the run in hour ALARM_HOUR, Mountain time) the script exits non-zero (failing the
workflow, so GitHub emails the owner) when every hill failed this run, or when any hill has been
stale for more than STALE_LIMIT_H hours. Other runs only print the problem, so it's one email a day.
The file is only rewritten when the hill data or the set of failing hills changes.
Tests: python3 -m pytest tests/
"""
import html, json, re, sys, time, urllib.request
from datetime import datetime, timezone, timedelta

# hill id in the app -> candidate OnTheSnow paths (first one that works wins)
HILLS = {
    "louise":       ["alberta/lake-louise"],
    "sunshine":     ["alberta/sunshine-village", "alberta/banff-sunshine"],
    "norquay":      ["alberta/ski-banff-norquay", "alberta/mt-norquay", "alberta/banff-norquay"],
    "nakiska":      ["alberta/nakiska-ski-area", "canada/nakiska-ski-area"],
    "marmot":       ["alberta/marmot-basin", "canada/marmot-basin"],
    "castle":       ["alberta/castle-mountain", "alberta/castle-mountain-resort"],
    "winsport":     ["alberta/canada-olympic-park", "alberta/winsport-canada-olympic-park"],
    "kickinghorse": ["british-columbia/kicking-horse", "british-columbia/kicking-horse-mountain-resort"],
    "revelstoke":   ["british-columbia/revelstoke-mountain", "british-columbia/revelstoke-mountain-resort"],
    "fernie":       ["british-columbia/fernie-alpine", "british-columbia/fernie-alpine-resort"],
    "panorama":     ["british-columbia/panorama-mountain-village", "british-columbia/panorama-mountain-resort", "british-columbia/panorama"],
    "kimberley":    ["british-columbia/kimberley-alpine-resort", "british-columbia/kimberley"],
    "whistler":     ["british-columbia/whistler-blackcomb"],
    "bigwhite":     ["british-columbia/big-white", "british-columbia/big-white-ski-resort"],
    "sunpeaks":     ["british-columbia/sun-peaks", "british-columbia/sun-peaks-resort"],
}
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"
MONTHS = {m: i for i, m in enumerate(["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"], 1)}
NUM = r"(\d+(?:\.\d+)?)"
UNIT = r"\s*(\"|”|″|in\b|cm\b)"

def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html", "Accept-Language": "en-CA,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")

def text_of(page):
    page = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", page)
    page = re.sub(r"(?s)<[^>]+>", " ", page)
    return re.sub(r"\s+", " ", html.unescape(page)).strip()

def to_cm(v, unit):
    v = float(v)
    return round(v if unit.startswith("cm") else v * 2.54)

def report_date(mon, day, now):
    d = datetime(now.year, MONTHS[mon], int(day))
    if d.date() > (now + timedelta(days=2)).date():   # e.g. "Dec 30" read in January
        d = d.replace(year=now.year - 1)
    return d.date().isoformat()

def parse(t, now):
    out = {}
    m = re.search(r"Snow Report Last Updated:?\s*([A-Z][a-z]{2})\w*\.?\s+(\d{1,2})", t)
    if m and m.group(1) in MONTHS: out["updated"] = report_date(m.group(1), m.group(2), now)
    m = re.search(r"is a " + NUM + UNIT + r" base depth", t)
    if m: out["base_cm"] = to_cm(m.group(1), m.group(2))
    m = re.search(r"Mid Mountain\s*" + NUM + UNIT, t)
    if m: out["mid_cm"] = to_cm(m.group(1), m.group(2))
    m = re.search(r"Summit\s*(?:[\d,]+\s*(?:'|ft|m)\s*)?" + NUM + UNIT, t)
    if m: out["summit_cm"] = to_cm(m.group(1), m.group(2))
    m = re.search(r"(?:5|7)-day total\s*" + NUM + UNIT + r"\s*((?:" + NUM + UNIT + r"\s*(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun|Today)\s*)+)", t)
    if m:
        out["recent_total_cm"] = to_cm(m.group(1), m.group(2))
        days = [{"label": lab, "cm": to_cm(v, u)} for v, u, lab in re.findall(NUM + UNIT + r"\s*(Mon|Tue|Wed|Thu|Fri|Sat|Sun|Today)", m.group(3))]
        out["days"] = days
        if days:
            out["new24_cm"] = days[-1]["cm"]
            out["new48_cm"] = sum(d["cm"] for d in days[-2:])
            out["latest_label"] = days[-1]["label"]
    elif re.search(r"No recent snowfall reported", t):
        out["new24_cm"] = 0; out["new48_cm"] = 0
    m = re.search(r"Lifts Open\s*(\d+)\s*/\s*(\d+)", t) or re.search(r"with (\d+) of (\d+) lifts open", t)
    if m: out["lifts_open"], out["lifts_total"] = int(m.group(1)), int(m.group(2))
    m = re.search(r"Runs Open\s*(\d+)\s*/\s*(\d+)", t)
    if m: out["runs_open"], out["runs_total"] = int(m.group(1)), int(m.group(2))
    m = re.search(r"Snow Reporter Comments?:?\s*(.{10,240}?)(?:\s+(?:SkiGPT|Read more|Lifts Open|Resort Overview|Powder Alerts)|$)", t)
    if m: out["comment"] = m.group(1).strip()
    out["closed"] = bool(re.search(r"is closed for the season", t))
    return out

# ---------- Resorts' own reports (centimetres, the numbers the hill posts) ----------
MONTHS_LONG = {m: i for i, m in enumerate(["january","february","march","april","may","june","july","august","september","october","november","december"], 1)}
def find_date(t, now):
    m = re.search(r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})", t)
    if m:
        try: return datetime(int(m.group(3)), MONTHS_LONG[m.group(1).lower()], int(m.group(2))).date().isoformat()
        except ValueError: pass
    return None
def cm_after(label, t):
    m = re.search(label + r"\s*:?\s*(\d+(?:\.\d+)?)\s*cm", t, re.I)
    return round(float(m.group(1))) if m else None

def lake_louise(now):
    """reports.skilouise.com: 'Back Bowls' (upper) and 'Mid Mountain' blocks in cm."""
    for url in ["https://reports.skilouise.com/", "https://www.skilouise.com/snow-conditions/"]:
        try: t = text_of(fetch(url))
        except Exception: continue
        up_i = t.find("Back Bowls"); mid_i = t.find("Mid Mountain")
        if up_i < 0 or mid_i < 0: continue
        up, mid = (t[up_i:mid_i], t[mid_i:mid_i + 600]) if up_i < mid_i else (t[up_i:up_i + 600], t[mid_i:up_i])
        out = {"source_name": "Lake Louise snow report", "url": url,
               "overnight_cm": cm_after(r"Overnight", up), "new24_cm": cm_after(r"Last 24 Hours", up), "new48_cm": cm_after(r"Last 48 Hours", up),
               "new7_cm": cm_after(r"Last 7 Days", up), "base_cm": cm_after(r"Snow Depth", up), "season_cm": cm_after(r"Year to Date", up),
               "mid_overnight_cm": cm_after(r"Overnight", mid), "mid_new24_cm": cm_after(r"Last 24 Hours", mid), "mid_new7_cm": cm_after(r"Last 7 Days", mid),
               "mid_cm": cm_after(r"Snow Depth", mid), "mid_season_cm": cm_after(r"Year to Date", mid),
               "upper_label": "Back Bowls", "updated": find_date(t, now)}
        m = re.search(r"(\d+)\s+Lifts?,", t)
        if m: out["lifts_open"] = int(m.group(1))
        if out["new24_cm"] is not None or out["base_cm"] is not None:
            return {k: v for k, v in out.items() if v is not None}
    return None

def sunshine(now):
    """skibanff.com current conditions: Upper Mountain (7 day, base, cumulative) and Mid Mountain (24h, 7 days, settled base)."""
    url = "https://www.skibanff.com/the-mountain/mountain-report/current-conditions"
    try: t = text_of(fetch(url))
    except Exception: return None
    up_i = t.find("Upper Mountain Snow Report"); mid_i = t.find("Mid Mountain Snow Report")
    if up_i < 0 and mid_i < 0: return None
    up = t[up_i:up_i + 400] if up_i >= 0 else ""; mid = t[mid_i:mid_i + 500] if mid_i >= 0 else ""
    out = {"source_name": "Sunshine Village mountain report", "url": url,
           "new24_cm": cm_after(r"24 Hours", mid) if cm_after(r"24 Hours", mid) is not None else cm_after(r"24 Hours", up),
           "overnight_cm": cm_after(r"Overnight", mid), "new48_cm": cm_after(r"48 Hours", mid),
           "new7_cm": cm_after(r"7 Days?", up) if cm_after(r"7 Days?", up) is not None else cm_after(r"7 Days?", mid),
           "base_cm": cm_after(r"Base", up), "season_cm": cm_after(r"Cumulative", up) or cm_after(r"Year", t),
           "mid_new7_cm": cm_after(r"7 Days?", mid), "mid_cm": cm_after(r"Settled Base", t),
           "upper_label": "Upper mountain", "updated": find_date(t, now)}
    if out["new24_cm"] is None and out["base_cm"] is None: return None
    return {k: v for k, v in out.items() if v is not None}

RESORT_READERS = {"louise": lake_louise, "sunshine": sunshine}

# ---------- Sanity checks: never let a site redesign overwrite good data with garbage ----------
STALE_LIMIT_H = 48           # a hill stale for longer than this fails the workflow (GitHub emails the owner)
ALARM_HOUR = 8               # only the run in this hour (Mountain time) fails on a problem: one email a day
LIMITS = {                   # plausible ranges in cm; anything outside means the page was misread
    "overnight_cm": 150, "new24_cm": 250, "new48_cm": 400, "new7_cm": 800, "recent_total_cm": 800,
    "mid_overnight_cm": 150, "mid_new24_cm": 250, "mid_new7_cm": 800,
    "base_cm": 1200, "mid_cm": 1200, "summit_cm": 1200, "season_cm": 3000, "mid_season_cm": 3000,
}
SNOW_KEYS = ("new24_cm", "base_cm", "mid_cm", "recent_total_cm", "new7_cm")
STATUS_KEYS = ("stale", "stale_since", "error")   # optional fields this script adds; the page treats them as extras

def problems(h, now):
    """Return a list of reasons this hill report looks wrong (empty list = looks fine)."""
    if not isinstance(h, dict): return ["not a report"]
    bad = []
    for k, top in LIMITS.items():
        v = h.get(k)
        if v is None: continue
        if not isinstance(v, (int, float)) or isinstance(v, bool) or v != v or not 0 <= v <= top:
            bad.append(f"{k}={v!r} out of range")
    for d in h.get("days") or []:
        v = d.get("cm") if isinstance(d, dict) else None
        if not isinstance(v, (int, float)) or not 0 <= v <= LIMITS["new24_cm"]: bad.append(f"day {d!r} out of range")
    for a, b, top in (("lifts_open", "lifts_total", 100), ("runs_open", "runs_total", 600)):
        o, t = h.get(a), h.get(b)
        if t is not None and not (isinstance(t, int) and 0 < t <= top): bad.append(f"{b}={t!r} implausible")
        if o is not None and not (isinstance(o, int) and 0 <= o <= (t if isinstance(t, int) else top)): bad.append(f"{a}={o!r} implausible")
    u = h.get("updated")
    if u is not None:
        try:
            ud = datetime.strptime(u, "%Y-%m-%d").date()
            if ud > (now + timedelta(days=2)).date() or ud < (now - timedelta(days=400)).date(): bad.append(f"updated={u} implausible")
        except (TypeError, ValueError): bad.append(f"updated={u!r} not a date")
    if not any(h.get(k) is not None for k in SNOW_KEYS) and not (h.get("closed") and u):
        bad.append("no snow numbers found")
    return bad

def merge(old, fresh, errors, now):
    """Combine this run's good reports with the previous file.

    A hill that failed or looked implausible keeps its previous good values, marked stale.
    Returns (data, alarms); alarms non-empty means the workflow should fail loudly."""
    stamp = now.isoformat(timespec="minutes")
    prev_hills = old.get("hills") or {}
    hills, alarms = {}, []
    for hid in HILLS:
        new = fresh.get(hid)
        if new is not None:
            bad = problems(new, now)
            if bad:
                errors[hid] = "implausible: " + "; ".join(bad)[:200]
                new = None
        if new is not None:
            hills[hid] = new
            continue
        prev = prev_hills.get(hid)
        if prev is None: continue      # never had a good report; nothing to show
        prev = dict(prev)
        if not prev.get("stale"):
            prev["stale"] = True
            prev["stale_since"] = stamp
            prev["error"] = (errors.get(hid) or "not read this run")[:200]
        hills[hid] = prev
        try:
            since = datetime.fromisoformat(prev["stale_since"])
            hours = (now - since).total_seconds() / 3600
        except (KeyError, TypeError, ValueError):
            hours = STALE_LIMIT_H + 1
        if hours > STALE_LIMIT_H:
            alarms.append(f"{hid}: stale for {hours:.0f} h ({prev.get('error')})")
    if not any(not h.get("stale") for h in hills.values()):
        alarms.insert(0, "every hill failed this run: the source pages may have changed")
    return {"source": "OnTheSnow (resort-reported)", "hills": hills, "errors": errors}, alarms

def scrape(now):
    """Read every hill. Returns ({hill id: report}, {key: error message})."""
    hills, errors = {}, {}
    for hid, paths in HILLS.items():
        if hid in RESORT_READERS:
            try: own = RESORT_READERS[hid](now)
            except Exception as e: own = None; errors[hid + "_resort"] = str(e)[:200]
            if own and problems(own, now):
                errors[hid + "_resort"] = "implausible: " + "; ".join(problems(own, now))[:200]; own = None
            if own:
                own.setdefault("updated", now.date().isoformat())
                # fill gaps (lifts, closed flag, summit) from OnTheSnow below, but keep the resort's own numbers
                hills[hid] = own
            else:
                errors[hid + "_resort"] = errors.get(hid + "_resort", "resort page not readable; using OnTheSnow")
        last = "not found"
        for p in paths:
            url = f"https://www.onthesnow.com/{p}/skireport"
            try:
                t = text_of(fetch(url))
            except Exception as e:
                last = f"{p}: {e}"; continue
            data = parse(t, now)
            if "updated" in data or "base_cm" in data:
                data["url"] = url
                if hid in hills:   # resort's own report wins; borrow only what it lacks
                    for k in ("lifts_open", "lifts_total", "runs_open", "runs_total", "closed", "summit_cm", "comment"):
                        if k in data and k not in hills[hid]: hills[hid][k] = data[k]
                else:
                    data["source_name"] = "OnTheSnow"
                    hills[hid] = data
                break
            last = f"{p}: page loaded but no snow report found"
        else:
            if hid not in hills: errors[hid] = last
        if SLEEP: time.sleep(SLEEP)   # be polite
    return hills, errors

SLEEP = 1.5

def same_content(old, data):
    """True when nothing a reader cares about changed: same hills, same failing hills.
    Ignores 'generated' and the wording of error messages, so retries and timeouts don't cause commits."""
    return (old.get("hills") == data["hills"] and old.get("source") == data["source"]
            and sorted(old.get("errors") or {}) == sorted(data["errors"]))

def main(path):
    now = datetime.now(timezone(timedelta(hours=-7)))   # Mountain Standard Time
    try:
        old = json.load(open(path))
    except Exception:
        old = {}
    fresh, errors = scrape(now)
    data, alarms = merge(old, fresh, errors, now)
    if same_content(old, data):
        print("No changes.")
    else:
        data["generated"] = now.isoformat(timespec="minutes")
        with open(path, "w") as f:
            json.dump(data, f, indent=1, sort_keys=True)
            f.write("\n")
        print(f"Wrote {len(data['hills'])} hills, {len(errors)} errors: {errors}")
    if alarms:
        print("SNOW REPORT PROBLEM:\n  " + "\n  ".join(alarms), file=sys.stderr)
        if now.hour == ALARM_HOUR:
            return 1
        print(f"(Not failing this run: problems fail only the daily {ALARM_HOUR}:00 run.)", file=sys.stderr)
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "snow-report.json"))
