"""Checks the Cloudflare Worker's Web Push encryption and VAPID signature with independent Python code."""
import base64, json, os, shutil, subprocess, pytest
cryptography = pytest.importorskip("cryptography")
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization, hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

HERE = os.path.dirname(__file__)
JS = """
import * as W from %s;
const [p256dh, auth] = process.argv.slice(2);
const kp = await crypto.subtle.generateKey({name:"ECDSA", namedCurve:"P-256"}, true, ["sign","verify"]);
const env = {VAPID_PRIVATE_JWK: JSON.stringify(await crypto.subtle.exportKey("jwk", kp.privateKey)), VAPID_PUBLIC: W.b64u.enc(await crypto.subtle.exportKey("raw", kp.publicKey))};
const body = await W.encryptPayload({keys:{p256dh, auth}}, new TextEncoder().encode('{"title":"hi"}'));
const due = W.dueAlerts({hills:{louise:{updated:"2026-12-05",overnight_cm:18},sunshine:{updated:"2026-12-05",new24_cm:3},norquay:{updated:"2026-12-04",new24_cm:40}}}, {hills:["louise","sunshine","norquay"],min:10}, "2026-12-05");
console.log(JSON.stringify({body: W.b64u.enc(body), hdr: await W.vapidHeader("https://web.push.apple.com/abc", env), due: due.map(a => a.hill)}));
"""

@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_worker_push_crypto(tmp_path):
    d = lambda s: base64.urlsafe_b64decode(s + "=" * (-len(s) % 4)); e = lambda b: base64.urlsafe_b64encode(b).decode().rstrip("=")
    script = tmp_path / "t.mjs"
    script.write_text(JS % json.dumps("file://" + os.path.abspath(os.path.join(HERE, "..", "worker", "alerts.js"))))
    ua = ec.generate_private_key(ec.SECP256R1())
    uapub = ua.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint); auth = os.urandom(16)
    out = json.loads(subprocess.check_output(["node", str(script), e(uapub), e(auth)]))
    b = d(out["body"]); salt, idlen = b[:16], b[20]; aspub = b[21:21 + idlen]; ct = b[21 + idlen:]
    shared = ua.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), aspub))
    h = lambda s, ikm, info, n: HKDF(hashes.SHA256(), n, s, info).derive(ikm)
    ikm = h(auth, shared, b"WebPush: info\0" + uapub + aspub, 32)
    pt = AESGCM(h(salt, ikm, b"Content-Encoding: aes128gcm\0", 16)).decrypt(h(salt, ikm, b"Content-Encoding: nonce\0", 12), ct, None)
    assert pt == b'{"title":"hi"}\x02'
    t = out["hdr"].split("t=")[1].split(",")[0]; k = out["hdr"].split("k=")[1]; h1, c1, s1 = t.split("."); sig = d(s1)
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), d(k)).verify(
        encode_dss_signature(int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big")), (h1 + "." + c1).encode(), ec.ECDSA(hashes.SHA256()))
    claims = json.loads(d(c1)); assert claims["aud"] == "https://web.push.apple.com" and claims["sub"].startswith("https://")
    assert out["due"] == ["louise"]
