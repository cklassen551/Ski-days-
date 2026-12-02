#!/usr/bin/env python3
"""Send pow-day push notifications to your phone from snow-report.json.

Secret (GitHub → Settings → Secrets and variables → Actions):
  PUSH_CONFIG  the setup code Ski Days shows under Settings → Pow alerts
               (base64url JSON: {sub: PushSubscription, d: VAPID private key, x/y: public key, hills: [...], min: cm})

Writes alerts/status.json (plain, no personal data) and alerts/sent.json (hashed hill+date keys
so the same alert isn't sent twice). Run with --test to send a test notification.
"""
import base64, datetime, hashlib, json, os, sys, tempfile

OUT = "alerts"
SITE = "https://klassen580.github.io/Ski-days-/"
NAMES = {"louise": "Lake Louise", "sunshine": "Sunshine Village", "norquay": "Mt. Norquay", "nakiska": "Nakiska",
         "castle": "Castle Mountain", "marmot": "Marmot Basin", "kickinghorse": "Kicking Horse", "revelstoke": "Revelstoke",
         "fernie": "Fernie", "panorama": "Panorama", "kimberley": "Kimberley", "whistler": "Whistler Blackcomb",
         "bigwhite": "Big White", "sunpeaks": "Sun Peaks", "winsport": "WinSport"}

def b64d(s): return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))

def load(path, default):
    try: return json.load(open(path))
    except Exception: return default

def write_status(**kw):
    path = os.path.join(OUT, "status.json"); old = load(path, {})
    if {k: v for k, v in old.items() if k != "updated"} != kw:
        kw["updated"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        json.dump(kw, open(path, "w"), indent=1)

def pick_alerts(report, cfg, today, sent):
    """Return [(key, title, body)] for watched hills whose own report today shows enough new snow."""
    out, hills = [], report.get("hills", {})
    for hid in cfg.get("hills", []):
        h = hills.get(hid)
        if not h or h.get("stale") or h.get("closed") or h.get("updated") != today: continue
        snow = max(h.get("overnight_cm") or 0, h.get("new24_cm") or 0)
        if snow < cfg.get("min", 10): continue
        key = hashlib.sha256(f"{hid}|{today}".encode()).hexdigest()[:16]
        if key in sent: continue
        name = (cfg.get("names") or {}).get(hid) or NAMES.get(hid, hid.title())
        kind = "overnight" if (h.get("overnight_cm") or 0) >= snow else "in 24h"
        extra = f" · base {h['base_cm']} cm" if h.get("base_cm") else ""
        out.append((key, f"❄️ Pow day at {name}!", f"{snow} cm {kind}{extra}. Tap for the full report."))
    return out

def sender(cfg):
    """Return send(title, body) -> HTTP status, using pywebpush with the VAPID key from the setup code."""
    from pywebpush import webpush, WebPushException
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives import serialization
    key = ec.derive_private_key(int.from_bytes(b64d(cfg["d"]), "big"), ec.SECP256R1())
    pem = tempfile.NamedTemporaryFile("wb", suffix=".pem", delete=False)
    pem.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())); pem.close()
    def send(title, body):
        try:
            r = webpush(subscription_info=cfg["sub"], data=json.dumps({"title": title, "body": body, "url": SITE}),
                        vapid_private_key=pem.name, vapid_claims={"sub": "https://klassen580.github.io"}, ttl=6 * 3600)
            return getattr(r, "status_code", 201)
        except WebPushException as e:
            return getattr(e.response, "status_code", 0) if e.response is not None else 0
        except Exception as e:
            print("push failed:", type(e).__name__, str(e)[:200]); return 0
    return send

def main(argv, send=None, today=None):
    os.makedirs(OUT, exist_ok=True)
    raw = os.environ.get("PUSH_CONFIG", "").strip()
    if not raw:
        write_status(ok=False, message="Not set up yet: add the PUSH_CONFIG secret from Ski Days → Settings → Pow alerts."); return 0
    try:
        cfg = json.loads(b64d(raw).decode())
        assert cfg["sub"]["endpoint"].startswith("https://") and cfg["d"]
    except Exception:
        write_status(ok=False, message="The PUSH_CONFIG secret isn't a valid setup code. Copy it again from Ski Days."); return 0
    send = send or sender(cfg)
    if "--test" in argv:
        code = send("🔔 Ski Days test", "Pow alerts are working. You'll hear from me when it dumps.")
        write_status(ok=code in (200, 201, 202), message=f"Test sent (push service answered {code})." if code in (200, 201, 202) else msg_for(code))
        return 0
    today = today or datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-7))).date().isoformat()   # Mountain Standard Time
    report = load("snow-report.json", {})
    sent_path = os.path.join(OUT, "sent.json"); sent = load(sent_path, {})
    sent = {k: v for k, v in sent.items() if v >= (datetime.date.fromisoformat(today) - datetime.timedelta(days=10)).isoformat()}
    alerts = pick_alerts(report, cfg, today, sent)
    for key, title, body in alerts:
        code = send(title, body)
        if code in (200, 201, 202): sent[key] = today
        else:
            write_status(ok=False, message=msg_for(code)); json.dump(sent, open(sent_path, "w"), indent=1); return 0
    json.dump(sent, open(sent_path, "w"), indent=1)
    write_status(ok=True, message=f"Watching {len(cfg.get('hills', []))} hill{'s' if len(cfg.get('hills', [])) != 1 else ''} for {cfg.get('min', 10)} cm or more.")
    return 0

def msg_for(code):
    if code in (404, 410): return "Your phone's alert subscription has expired. In Ski Days, turn pow alerts on again and update PUSH_CONFIG."
    if code in (401, 403): return "The push service rejected the setup code. Turn pow alerts on again in Ski Days and update PUSH_CONFIG."
    return f"Couldn't send the alert (push service answered {code}). Will try again next hour."

if __name__ == "__main__":
    sys.exit(main(sys.argv))
