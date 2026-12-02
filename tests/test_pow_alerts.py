import base64, json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import pow_alerts as P

def setup(tmp_path, monkeypatch, hills, cfg=None):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "snow-report.json").write_text(json.dumps({"hills": hills}))
    cfg = cfg or {"sub": {"endpoint": "https://push.example/x", "keys": {}}, "d": "AA", "hills": ["louise", "sunshine"], "min": 10}
    monkeypatch.setenv("PUSH_CONFIG", base64.urlsafe_b64encode(json.dumps(cfg).encode()).decode().rstrip("="))

def test_alerts_once_per_hill_per_day(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch, {"louise": {"updated": "2026-12-05", "overnight_cm": 15},
                                  "sunshine": {"updated": "2026-12-05", "new24_cm": 4}})
    sent = []
    P.main([], lambda t, b: sent.append(t) or 201, "2026-12-05")
    P.main([], lambda t, b: sent.append(t) or 201, "2026-12-05")
    assert sent == ["❄️ Pow day at Lake Louise!"]

def test_skips_stale_closed_and_old_reports(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch, {"louise": {"updated": "2026-12-04", "new24_cm": 40},
                                  "sunshine": {"updated": "2026-12-05", "new24_cm": 40, "stale": True}})
    sent = []
    P.main([], lambda t, b: sent.append(t) or 201, "2026-12-05")
    assert sent == []

def test_expired_subscription_is_reported(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch, {"louise": {"updated": "2026-12-05", "new24_cm": 30}})
    P.main([], lambda t, b: 410, "2026-12-05")
    st = json.loads((tmp_path / "alerts" / "status.json").read_text())
    assert not st["ok"] and "expired" in st["message"]
    assert json.loads((tmp_path / "alerts" / "sent.json").read_text()) == {}

def test_missing_or_bad_secret(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PUSH_CONFIG", "")
    P.main([], lambda t, b: 201)
    assert "Not set up" in json.loads((tmp_path / "alerts" / "status.json").read_text())["message"]
    monkeypatch.setenv("PUSH_CONFIG", "not-a-code")
    P.main([], lambda t, b: 201)
    assert "isn't a valid" in json.loads((tmp_path / "alerts" / "status.json").read_text())["message"]
