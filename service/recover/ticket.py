"""Signed tickets. mailcow's php-fpm (mailcow/auth.php) signs who is asking, and for which order; the web app in between
can pass a ticket on, but cannot make or change one."""
import base64
import hashlib
import hmac
import json
import time

LIFETIME = 60
ROLES = ("user", "domainadmin", "admin")
MAX = 60_000
LETTERS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-")


class Refused(Exception):
    """An order that is not carried out. The code is shown to the user in their own language."""
    def __init__(self, code="refused"):
        super().__init__(code)
        self.code = code


def _un64(text):
    return base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)


def check(raw, key, order, now=None):
    now = time.time() if now is None else now
    if not key or len(key) < 32:
        raise RuntimeError("the ticket key is missing or too short")
    parts = raw.split(".") if isinstance(raw, str) and len(raw) <= MAX else ()
    if len(parts) != 2 or not all(x and LETTERS.issuperset(x) for x in parts):
        raise Refused("signin")
    body, mac = parts
    try:
        good = hmac.compare_digest(_un64(mac), hmac.new(key, body.encode(), hashlib.sha256).digest())
    except ValueError:
        good = False
    if not good:
        raise Refused("signin")
    t = json.loads(_un64(body))
    # Everything below is signed by mailcow's side; the checks catch old tickets and ones for another order.
    if not (now - 5 <= t["exp"] <= now + LIFETIME + 5):
        raise Refused("signin")
    if t["method"] != "POST" or t["path"] != f"/recover/api/{order}":
        raise Refused("signin")
    if t["role"] not in ROLES or not t["user"]:
        raise Refused("signin")
    # Someone who uses mailcow's "log in as" would see a user's mail without leaving a trace here.
    if t.get("via"):
        raise Refused("login_as")
    return {"user": t["user"].lower(), "role": t["role"], "domains": [d.lower() for d in t["domains"]], "lang": t.get("lang", "")}
