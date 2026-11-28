"""Offline tests for scripts/scrape_snow.py. Run: python3 -m pytest tests/
The HTML fixtures are small synthetic pages shaped like the real ones; no network is used."""
import json, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import scrape_snow as ss  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures"
MST = timezone(timedelta(hours=-7))
NOW = datetime(2026, 11, 28, 5, 0, tzinfo=MST)


def page(name):
    return (FIX / name).read_text()


def otsu(path):
    return f"https://www.onthesnow.com/{path}/skireport"


# ---------- parsing ----------
def test_parse_onthesnow_inches():
    d = ss.parse(ss.text_of(page("onthesnow_whistler.html")), NOW)
    assert d["updated"] == "2026-11-27"
    assert d["base_cm"] == 107 and d["mid_cm"] == 102 and d["summit_cm"] == 107
    assert [x["cm"] for x in d["days"]] == [0, 8, 28, 20, 3]
    assert d["new24_cm"] == 3 and d["new48_cm"] == 23 and d["latest_label"] == "Fri"
    assert (d["lifts_open"], d["lifts_total"], d["runs_open"], d["runs_total"]) == (10, 26, 10, 295)
    assert d["comment"].startswith("Fresh snow up top")
    assert d["closed"] is False
    assert ss.problems(d, NOW) == []


def test_parse_closed_hill_cm():
    d = ss.parse(ss.text_of(page("onthesnow_castle_cm.html")), NOW)
    assert d["closed"] is True and d["new24_cm"] == 5 and "base_cm" not in d
    assert ss.problems(d, NOW) == []


def test_resort_readers(monkeypatch):
    pages = {"https://reports.skilouise.com/": page("louise.html"),
             "https://www.skibanff.com/the-mountain/mountain-report/current-conditions": page("sunshine.html")}
    monkeypatch.setattr(ss, "fetch", lambda url: pages[url])
    lou = ss.lake_louise(NOW)
    assert (lou["new24_cm"], lou["base_cm"], lou["mid_cm"], lou["season_cm"], lou["lifts_open"]) == (2, 26, 22, 59, 5)
    assert lou["updated"] == "2026-11-28"
    sun = ss.sunshine(NOW)
    assert (sun["new24_cm"], sun["base_cm"], sun["mid_cm"], sun["new7_cm"], sun["season_cm"]) == (2, 49, 35, 21, 84)
    assert ss.problems(lou, NOW) == [] and ss.problems(sun, NOW) == []


# ---------- plausibility ----------
@pytest.mark.parametrize("bad", [
    {"base_cm": -5}, {"base_cm": 5000}, {"new24_cm": "lots"}, {"new24_cm": 900},
    {"new24_cm": 1, "lifts_open": 40, "lifts_total": 13}, {"new24_cm": 1, "updated": "2031-01-01"},
    {"new24_cm": 1, "days": [{"label": "Mon", "cm": -1}]}, {"closed": False}, {},
])
def test_problems_flags_nonsense(bad):
    assert ss.problems(bad, NOW)


def test_garbage_page_is_flagged():
    d = ss.parse(ss.text_of(page("onthesnow_garbage.html")), NOW)
    assert "base_cm" in d            # the patterns did match ...
    assert ss.problems(d, NOW)       # ... but the values are rejected


# ---------- merge / staleness ----------
GOOD = {"base_cm": 30, "new24_cm": 2, "updated": "2026-11-27", "source_name": "OnTheSnow"}


def test_failed_hill_keeps_previous_values_and_goes_stale():
    old = {"hills": {"norquay": dict(GOOD), "whistler": dict(GOOD)}}
    errs = {"norquay": "HTTP Error 500"}
    data, alarms = ss.merge(old, {"whistler": dict(GOOD, base_cm=110)}, errs, NOW)
    n = data["hills"]["norquay"]
    assert n["base_cm"] == 30 and n["stale"] is True and n["stale_since"] == NOW.isoformat(timespec="minutes")
    assert "500" in n["error"]
    assert data["hills"]["whistler"]["base_cm"] == 110 and "stale" not in data["hills"]["whistler"]
    assert alarms == []


def test_implausible_fresh_value_does_not_overwrite():
    old = {"hills": {"sunpeaks": dict(GOOD)}}
    data, _ = ss.merge(old, {"sunpeaks": dict(GOOD, base_cm=2152), "whistler": dict(GOOD)}, {}, NOW)
    assert data["hills"]["sunpeaks"]["base_cm"] == 30 and data["hills"]["sunpeaks"]["stale"]
    assert data["errors"]["sunpeaks"].startswith("implausible")


def test_stale_since_is_kept_and_alarms_after_48h():
    since = (NOW - timedelta(hours=49)).isoformat(timespec="minutes")
    old = {"hills": {"norquay": dict(GOOD, stale=True, stale_since=since, error="x")}}
    data, alarms = ss.merge(old, {"whistler": dict(GOOD)}, {}, NOW)
    assert data["hills"]["norquay"]["stale_since"] == since
    assert len(alarms) == 1 and alarms[0].startswith("norquay")
    # 47 h is still fine
    old["hills"]["norquay"]["stale_since"] = (NOW - timedelta(hours=47)).isoformat(timespec="minutes")
    assert ss.merge(old, {"whistler": dict(GOOD)}, {}, NOW)[1] == []


def test_recovered_hill_drops_stale_marks():
    old = {"hills": {"norquay": dict(GOOD, stale=True, stale_since="2026-11-27T05:00-07:00", error="x")}}
    data, alarms = ss.merge(old, {"norquay": dict(GOOD)}, {}, NOW)
    assert not set(ss.STATUS_KEYS) & set(data["hills"]["norquay"]) and alarms == []


def test_all_hills_failing_alarms():
    old = {"hills": {"norquay": dict(GOOD)}}
    _, alarms = ss.merge(old, {}, {"norquay": "boom"}, NOW)
    assert alarms and "every hill failed" in alarms[0]
    _, alarms = ss.merge(old, {"norquay": {"base_cm": -1}}, {}, NOW)
    assert alarms and "every hill failed" in alarms[0]


def test_same_content_ignores_timestamp_and_error_wording():
    a = {"source": "OnTheSnow (resort-reported)", "hills": {"x": dict(GOOD)}, "errors": {"winsport": "timeout"}, "generated": "t1"}
    b = {"source": "OnTheSnow (resort-reported)", "hills": {"x": dict(GOOD)}, "errors": {"winsport": "HTTP 404"}}
    assert ss.same_content(a, b)
    assert not ss.same_content(a, dict(b, errors={}))
    assert not ss.same_content(a, dict(b, hills={"x": dict(GOOD, new24_cm=3)}))


# ---------- end to end, with fake pages ----------
def run_main(tmp_path, monkeypatch, pages, old):
    path = tmp_path / "snow-report.json"
    path.write_text(json.dumps(old))

    def fake_fetch(url):
        if url in pages: return pages[url]
        raise OSError("HTTP Error 404: Not Found")
    monkeypatch.setattr(ss, "fetch", fake_fetch)
    monkeypatch.setattr(ss, "SLEEP", 0)

    class FixedNow(datetime):
        @classmethod
        def now(cls, tz=None): return NOW
    monkeypatch.setattr(ss, "datetime", FixedNow)
    code = ss.main(str(path))
    return code, json.loads(path.read_text())


def test_main_redesign_keeps_old_data(tmp_path, monkeypatch):
    old = {"source": "OnTheSnow (resort-reported)", "generated": "2026-11-28T04:00-07:00", "errors": {},
           "hills": {"whistler": dict(GOOD, base_cm=107), "castle": dict(GOOD, closed=True)}}
    pages = {otsu("british-columbia/whistler-blackcomb"): page("onthesnow_redesigned.html"),
             otsu("alberta/castle-mountain"): page("onthesnow_castle_cm.html")}
    code, out = run_main(tmp_path, monkeypatch, pages, old)
    assert code == 0
    assert out["hills"]["whistler"]["base_cm"] == 107 and out["hills"]["whistler"]["stale"] is True
    assert out["hills"]["castle"]["new24_cm"] == 5 and "stale" not in out["hills"]["castle"]
    assert set(out["hills"]) == {"whistler", "castle"}


def test_main_everything_broken_exits_nonzero_in_alarm_hour(tmp_path, monkeypatch):
    monkeypatch.setattr(ss, "ALARM_HOUR", NOW.hour)
    old = {"hills": {"whistler": dict(GOOD)}}
    code, out = run_main(tmp_path, monkeypatch, {}, old)
    assert code == 1 and out["hills"]["whistler"]["stale"] is True


def test_main_everything_broken_only_warns_outside_alarm_hour(tmp_path, monkeypatch):
    monkeypatch.setattr(ss, "ALARM_HOUR", (NOW.hour + 1) % 24)
    old = {"hills": {"whistler": dict(GOOD)}}
    code, out = run_main(tmp_path, monkeypatch, {}, old)
    assert code == 0 and out["hills"]["whistler"]["stale"] is True


def test_main_unchanged_data_does_not_rewrite(tmp_path, monkeypatch):
    pages = {otsu("alberta/castle-mountain"): page("onthesnow_castle_cm.html")}
    code, first = run_main(tmp_path, monkeypatch, pages, {})
    assert code == 0 and "generated" in first
    path = tmp_path / "snow-report.json"
    first["generated"] = "sentinel"
    first["errors"] = {k: "different wording" for k in first["errors"]}
    path.write_text(json.dumps(first))
    monkeypatch.setattr(ss, "fetch", lambda url: pages[url] if url in pages else (_ for _ in ()).throw(OSError("timeout")))
    assert ss.main(str(path)) == 0
    assert json.loads(path.read_text())["generated"] == "sentinel"


def test_current_snow_report_passes_checks():
    data = json.loads((ROOT / "snow-report.json").read_text())
    for hid, h in data["hills"].items():
        assert hid in ss.HILLS
        now = datetime.fromisoformat(data["generated"])
        assert ss.problems(h, now) == [], hid
