# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Sign in with GitHub or Google as a way to pair a browser (OAuth 2.0 device flow, RFC 8628).

Not an account system: you link your GitHub or Google identity once from a paired browser, and
from then on any browser on this computer can pair by signing in there, with that provider's own
protections (its two-factor, its recovery) in front. The password and the one-time link stay.

What it needs: an OAuth application registered under your own name at the provider, whose public
client id goes in ~/.lunete/sso.json (Google also issues a "client secret" for installed apps,
which it treats as public; it is kept in the same owner-only file, never synced). What it costs:
each sign-in tells the provider that you use Lunete, and pairing this way needs the internet.

The flow: Lunete asks the provider for a short code, shows it with a link; you confirm it at
the provider; Lunete polls until the provider hands over a token, asks who you are, and
compares that with the linked identity. A match pairs the browser and counts as a second factor;
anything else is refused and raises an alert. Tokens are used once, for that question, and dropped.
"""

from __future__ import annotations

import json
import math
import threading
import time
from http import client
from urllib import error, parse, request

from . import env, me
from .auth import new_token, write_private

PROVIDERS = {
    "github": {"name": "GitHub", "device": "https://github.com/login/device/code", "token": "https://github.com/login/oauth/access_token",
               "identity": "https://api.github.com/user", "scope": "read:user", "secret": False,
               "parse": lambda d: {"id": str(d["id"]), "name": str(d["login"])}},
    "google": {"name": "Google", "device": "https://oauth2.googleapis.com/device/code", "token": "https://oauth2.googleapis.com/token",
               "identity": "https://www.googleapis.com/oauth2/v3/userinfo", "scope": "email", "secret": True,
               "parse": lambda d: {"id": str(d["sub"]), "name": str(d.get("email") or d["sub"])}},
}
GRANT = "urn:ietf:params:oauth:grant-type:device_code"
FLOW_MAX_S = 900
POLL_MIN_S = 1.0
MAX_PENDING = 5
KEEP_S = 60  # a sign-in is forgotten, and its place is free, this long after its code ran out, whatever its last question to the provider does


class SsoError(Exception):
    pass


def _url(provider: str, which: str) -> str:
    fake = env("SSO_FAKE")  # tests only: a local stand-in for the provider
    return f"{fake}/{provider}/{which}" if fake else PROVIDERS[provider][which]


def _call(url: str, form: dict | None = None, token: str | None = None) -> dict:
    fake = env("SSO_FAKE")  # the tests' stand-in provider, the only exception
    if not (url.startswith("https://") or (fake and url.startswith(fake + "/"))):
        raise SsoError(f"refusing a non-https address: {url[:60]}")
    data = parse.urlencode(form).encode() if form is not None else None
    headers = {"Accept": "application/json", "User-Agent": "Lunete"}
    if data is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        req = request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")  # noqa: S310 -- https only
        with request.urlopen(req, timeout=20) as r:  # noqa: S310 -- https only, checked above
            d = json.loads(r.read().decode("utf-8") or "{}")
    except error.HTTPError as e:
        try:
            d = json.loads(e.read().decode("utf-8"))  # OAuth errors come as JSON with a 4xx status
        except (OSError, ValueError, RecursionError, client.HTTPException):
            raise SsoError(f"the provider answered {e.code}") from e
    except (error.URLError, OSError, ValueError, RecursionError, client.HTTPException) as e:  # HTTPException: cut off
        raise SsoError(f"couldn't reach the provider: {getattr(e, 'reason', e)}") from e
    if not isinstance(d, dict):
        raise SsoError("the provider's answer made no sense")
    return d


def _shape(data) -> dict:
    """What sso.json may hold: per provider, text values. A damaged file means that much is not set up."""
    if not isinstance(data, dict):
        return {}
    out = {p: {k: v for k, v in c.items() if isinstance(v, str)} for p, c in data.items() if isinstance(c, dict)}
    for c in out.values():
        if not (c.get("id") and c.get("name")):
            c.pop("id", None)
            c.pop("name", None)
    return out


class Sso:
    def __init__(self, home, alerter=None):
        self.file = home / "sso.json"
        self.alerter = alerter
        self.lock = threading.Lock()
        self.flows: dict[str, dict] = {}
        self._cfg: dict = {}
        self._stamp: tuple | None = None

    # ------------------------------------------------------------ configuration
    @property
    def cfg(self) -> dict:
        """Re-read when the file changes, so `sso link` and `sso unlink` apply without a restart.
        Read only: a change goes to a copy (_draft), which _save writes."""
        try:
            st = self.file.stat()
            stamp = (st.st_mtime_ns, st.st_ino, st.st_size)  # as for the owner key, see auth.Owner.key
            if stamp != self._stamp:
                self._cfg, self._stamp = _shape(json.loads(self.file.read_text(encoding="utf-8"))), stamp
        except (OSError, ValueError, RecursionError):
            self._cfg, self._stamp = {}, None
        return self._cfg

    def _draft(self) -> dict:
        return {p: dict(c) for p, c in self.cfg.items()}

    def _save(self, cfg: dict) -> None:
        write_private(self.file, json.dumps(cfg))

    def _alert(self, severity, source, title, detail="", fp=None, expected=True):
        if self.alerter:
            self.alerter.raise_(severity, source, title, detail, fingerprint=fp, expected=expected)

    def configured(self, provider: str) -> bool:
        return bool(self.cfg.get(provider, {}).get("client_id"))

    def linked(self, provider: str) -> dict | None:
        c = self.cfg.get(provider, {})
        return {"id": c["id"], "name": c["name"]} if c.get("id") else None

    def available(self) -> dict:
        """What an unpaired page may know: which providers can pair a browser right now."""
        return {p: {"name": PROVIDERS[p]["name"], "available": self.configured(p) and self.linked(p) is not None} for p in PROVIDERS}

    def status(self) -> dict:
        return {p: {"name": PROVIDERS[p]["name"], "configured": self.configured(p), "needs_secret": PROVIDERS[p]["secret"],
                    "linked": (self.linked(p) or {}).get("name")} for p in PROVIDERS}

    def configure(self, provider: str, client_id: str, client_secret: str | None = None) -> None:
        if provider not in PROVIDERS:
            raise SsoError("unknown provider")
        client_id = client_id.strip() if isinstance(client_id, str) else ""
        client_secret = client_secret.strip() if isinstance(client_secret, str) else ""
        if not client_id or len(client_id) > 200:
            raise SsoError("a client id is needed")
        if PROVIDERS[provider]["secret"] and not client_secret:
            raise SsoError(f"{PROVIDERS[provider]['name']} also issues a client secret for installed apps; paste it too")
        with self.lock:
            cfg = self._draft()
            c = cfg.setdefault(provider, {})
            c["client_id"] = client_id
            if client_secret:
                c["client_secret"] = client_secret
            self._save(cfg)

    def unlink(self, provider: str) -> None:
        with self.lock:
            cfg = self._draft()
            c = cfg.get(provider, {})
            was = c.pop("name", None)
            c.pop("id", None)
            self._save(cfg)
        if was:
            self._alert("medium", "security", f"{PROVIDERS[provider]['name']} account unlinked",
                        f"'{was}' can no longer pair a browser by signing in.", f"sso-unlink-{provider}")

    # ------------------------------------------------------------ the device flow
    def start(self, provider: str, purpose: str) -> dict:
        if provider not in PROVIDERS or purpose not in ("link", "pair"):
            raise SsoError("unknown provider or purpose")
        if not self.configured(provider):
            raise SsoError(f"{PROVIDERS[provider]['name']} sign-in isn't set up here (Settings > Pairing)")
        if purpose == "pair" and not self.linked(provider):
            raise SsoError(f"no {PROVIDERS[provider]['name']} account is linked yet")
        with self.lock:
            now = time.time()
            self.flows = {k: f for k, f in self.flows.items() if now < f["expires_at"] + KEEP_S}
            # Each keeps its place until it is answered or its own thread sees that its code ran out. That thread may be waiting for
            # a provider that hangs, so the time named here is the one when the line above frees the place without it.
            ends = [f["expires_at"] + KEEP_S for f in self.flows.values() if f["status"] == "pending"]
            if len(ends) >= MAX_PENDING:
                left = max(1, math.ceil((min(ends) - now) / 60))
                raise SsoError(f"{len(ends)} sign-ins were started here and not finished; the next one can start in {left} minute{'s' * (left > 1)}"
                               " at the latest" + (f". To pair now, run `{me()} pair --open` in a terminal on this computer" if purpose == "pair" else ""))
            # The place is taken before the provider is asked, so sign-ins started together can't all pass the cap.
            flow = {"id": new_token(), "provider": provider, "purpose": purpose, "expires_at": now + FLOW_MAX_S,
                    "status": "pending", "identity": None, "why": None, "consumed": False}
            self.flows[flow["id"]] = flow
        try:
            d = _call(_url(provider, "device"), {"client_id": self.cfg.get(provider, {}).get("client_id", ""),
                                                 "scope": PROVIDERS[provider]["scope"]})
            if "device_code" not in d:
                raise SsoError(d.get("error_description") or d.get("error") or "the provider refused to start a sign-in")
            flow.update({"device_code": d["device_code"], "user_code": str(d.get("user_code", "")),
                         "uri": str(d.get("verification_uri") or d.get("verification_url") or ""),
                         # never later than it was while the provider was asked: a sign-in refused meanwhile was told so
                         "expires_at": min(time.time() + int(d.get("expires_in", 600)), flow["expires_at"]),
                         "interval": max(POLL_MIN_S, float(d.get("interval", 5)))})
        except BaseException:
            with self.lock:
                self.flows.pop(flow["id"], None)
            raise
        threading.Thread(target=self._poll, args=(flow,), daemon=True, name="lunete-sso").start()
        return {"id": flow["id"], "user_code": flow["user_code"], "uri": flow["uri"], "expires_in": int(flow["expires_at"] - time.time()),
                "provider": PROVIDERS[provider]["name"]}

    def _poll(self, flow: dict) -> None:
        try:
            self._follow(flow)
        except Exception as e:  # a thread that just died would leave the page waiting for ever
            flow["status"], flow["why"] = "error", f"the sign-in failed: {type(e).__name__}"

    def _follow(self, flow: dict) -> None:
        provider, cfg = flow["provider"], self.cfg.get(flow["provider"], {})
        form = {"client_id": cfg.get("client_id", ""), "device_code": flow["device_code"], "grant_type": GRANT}
        if PROVIDERS[provider]["secret"]:
            form["client_secret"] = cfg.get("client_secret", "")
        while flow["status"] == "pending":
            time.sleep(flow["interval"])
            if time.time() > flow["expires_at"]:
                flow["status"], flow["why"] = "expired", "the code expired; start again"
                return
            try:
                d = _call(_url(provider, "token"), form)
            except SsoError as e:
                flow["status"], flow["why"] = "error", str(e)
                return
            if d.get("access_token"):
                try:
                    who = PROVIDERS[provider]["parse"](_call(_url(provider, "identity"), token=d["access_token"]))
                except (SsoError, KeyError, TypeError, ValueError) as e:
                    flow["status"], flow["why"] = "error", f"the provider didn't say who signed in ({e})"
                    return
                self._finish(flow, who)
                return
            err = d.get("error", "")
            if err == "authorization_pending":
                continue
            if err == "slow_down":
                flow["interval"] += 5
                continue
            flow["status"] = "denied" if err == "access_denied" else "expired" if err == "expired_token" else "error"
            flow["why"] = {"denied": "you declined at the provider", "expired": "the code expired; start again"}.get(flow["status"]) \
                or d.get("error_description") or err or "the provider refused"
            return

    def _finish(self, flow: dict, who: dict) -> None:
        name, provider = PROVIDERS[flow["provider"]]["name"], flow["provider"]
        if flow["purpose"] == "link":
            with self.lock:
                cfg = self._draft()
                cfg.setdefault(provider, {}).update({"id": who["id"], "name": who["name"]})
                self._save(cfg)
            flow["status"], flow["identity"] = "ok", who["name"]
            self._alert("medium", "security", f"{name} account linked: {who['name']}",
                        "Any browser on this computer can now pair by signing in there. Unlink it in Settings > Pairing.", f"sso-link-{provider}")
            return
        allowed = self.linked(provider)
        if allowed and allowed["id"] == who["id"]:
            flow["who"], flow["identity"], flow["status"] = who["id"], who["name"], "ok"
        else:
            flow["status"], flow["why"] = "refused", f"that {name} account isn't the linked one"
            self._alert("medium", "refused_access", f"A sign-in with {name} as '{who['name']}' was refused",
                        "Only the linked account may pair a browser this way.", f"sso-refused-{provider}", expected=False)

    def poll(self, flow_id) -> dict | None:
        flow = self.flows.get(flow_id) if isinstance(flow_id, str) else None
        if not flow:
            return None
        if flow["status"] == "ok" and flow["purpose"] == "pair" and not self._still_linked(flow):
            # Unlinked or changed since it was confirmed: the page must not be told it paired.
            flow["status"], flow["why"] = "refused", "that account was unlinked here before the sign-in finished"
        return {"status": flow["status"], "why": flow["why"], "identity": flow["identity"], "purpose": flow["purpose"],
                "provider": PROVIDERS[flow["provider"]]["name"]}

    def _still_linked(self, flow: dict) -> bool:
        return (self.linked(flow["provider"]) or {}).get("id") == flow.get("who")

    def consume(self, flow_id) -> dict | None:
        """A finished pairing flow, once: the caller issues the session."""
        with self.lock:
            flow = self.flows.get(flow_id) if isinstance(flow_id, str) else None
            if not flow or flow["status"] != "ok" or flow["purpose"] != "pair" or flow["consumed"]:
                return None
            if not self._still_linked(flow):  # unlinked or changed since it was confirmed
                return None
            flow["consumed"] = True
            return {"identity": flow["identity"], "provider": flow["provider"]}
