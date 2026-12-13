"""desk2app server-side SDK. No dependencies, Python 3.9+.

Never use a project API key in browser or frontend code.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from typing import Any, Mapping, Optional, Sequence, Union
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

__version__ = "1.0.0"
__all__ = ["Desk2App", "Desk2AppError", "verify_webhook"]

Json = dict[str, Any]
JsonList = list[Json]


class Desk2AppError(Exception):
    """The API refused the request (or a webhook signature is wrong)."""

    def __init__(self, status: int, code: str, message: str, details: Any = None) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details


def _clean(body: Mapping[str, Any]) -> Json:
    return {k: v for k, v in body.items() if v is not None}


class Desk2App:
    """Client for one desk2app project.

    api_key:  project key (d2a_proj_...); default: the DESK2APP_API_KEY environment variable.
    base_url: default: DESK2APP_API_URL or https://desk2app.com.
    timeout:  seconds per request.
    """

    def __init__(self, api_key: Optional[str] = None, base_url: Optional[str] = None, timeout: float = 10.0) -> None:
        self._key = api_key or os.environ.get("DESK2APP_API_KEY", "")
        if not self._key:
            raise ValueError("desk2app: missing api_key (set DESK2APP_API_KEY)")
        self._base = (base_url or os.environ.get("DESK2APP_API_URL") or "https://desk2app.com").rstrip("/")
        if not self._base.startswith(("https://", "http://")):
            raise ValueError("desk2app: base_url must start with https:// or http://")
        self._timeout = timeout
        self.notifications = _Notifications(self)
        self.approvals = _Approvals(self)
        self.pairing = _Pairing(self)
        self.connections = _Connections(self)

    def request(self, method: str, path: str, body: Optional[Mapping[str, Any]] = None) -> Json:
        """Call any endpoint of the REST API (https://desk2app.com/openapi.json)."""
        headers = {"Authorization": f"Bearer {self._key}", "Accept": "application/json", "User-Agent": f"desk2app-python/{__version__}"}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        try:
            with urlopen(Request(self._base + path, data=data, headers=headers, method=method), timeout=self._timeout) as res:
                raw = res.read()
        except HTTPError as exc:
            with exc:
                raw = exc.read()
            try:
                err = json.loads(raw).get("error") or {}
            except (ValueError, AttributeError):
                err = {}
            raise Desk2AppError(exc.code, err.get("code", "http_error"), err.get("message", f"HTTP {exc.code}"), err.get("details")) from None
        out: Json = json.loads(raw) if raw else {}
        return out


class _Resource:
    def __init__(self, client: Desk2App) -> None:
        self._c = client


class _Notifications(_Resource):
    def send(self, title: str, *, user_id: Optional[str] = None, body: Optional[str] = None, deep_link: Optional[str] = None,
             category: Optional[str] = None, priority: Optional[str] = None, dedupe_key: Optional[str] = None) -> Json:
        """Send a push notification. Returns id, status ("accepted", "duplicate" or "no_recipients") and recipients.

        user_id:    your own id for the person. A system without a website may leave it out to reach everyone connected.
        deep_link:  path in your web app ("/leads/123"); for a system: a full https URL.
        dedupe_key: the same key within 24 hours sends only one notification.
        """
        return self._c.request("POST", "/v1/notifications", _clean({
            "title": title, "userId": user_id, "body": body, "deepLink": deep_link,
            "category": category, "priority": priority, "dedupeKey": dedupe_key}))

    def get(self, notification_id: str) -> Json:
        """Delivery status. Only "received" and "opened" are confirmed by the phone."""
        return self._c.request("GET", f"/v1/notifications/{quote(notification_id, safe='')}")


class _Approvals(_Resource):
    def request(self, title: str, *, user_id: Optional[str] = None, body: Optional[str] = None, deep_link: Optional[str] = None,
                actions: Optional[Sequence[Mapping[str, Any]]] = None, expires_in: Optional[int] = None,
                require_biometric: Optional[bool] = None, dedupe_key: Optional[str] = None) -> Json:
        """Ask someone to approve or reject on their iPhone (Face ID by default). Returns id and status.

        actions:    default [{"id": "approve", "label": "Approve"}, {"id": "reject", "label": "Reject"}].
        expires_in: seconds until the request expires, default 24 hours.
        """
        return self._c.request("POST", "/v1/approvals", _clean({
            "title": title, "userId": user_id, "body": body, "deepLink": deep_link,
            "actions": [dict(a) for a in actions] if actions is not None else None,
            "expiresIn": expires_in, "requireBiometric": require_biometric, "dedupeKey": dedupe_key}))

    def get(self, approval_id: str) -> Json:
        """status is "pending", "decided" or "expired"; decision is set when decided."""
        return self._c.request("GET", f"/v1/approvals/{quote(approval_id, safe='')}")

    def list(self, *, status: Optional[str] = None, since: Optional[str] = None, user_id: Optional[str] = None, limit: Optional[int] = None) -> JsonList:
        """Approvals, newest first."""
        q = urlencode(_clean({"status": status, "since": since, "userId": user_id, "limit": limit}))
        found: JsonList = self._c.request("GET", "/v1/approvals" + (f"?{q}" if q else ""))["approvals"]
        return found

    def wait(self, approval_id: str, *, timeout: float = 600, interval: float = 3) -> Json:
        """Block until the approval is decided or expired. For scripts and agents; use a webhook in a web server.

        Raises TimeoutError when there is no answer within `timeout` seconds: treat that as "not approved".
        """
        end = time.monotonic() + timeout
        while True:
            approval = self.get(approval_id)
            if approval["status"] != "pending":
                return approval
            if time.monotonic() + interval > end:
                raise TimeoutError(f"desk2app: no decision on {approval_id} within {timeout:g} seconds")
            time.sleep(interval)


class _Pairing(_Resource):
    def create(self, user_id: str, *, display_name: Optional[str] = None) -> Json:
        """One-time link and code so this logged-in user can connect their phone. Show it only to that user."""
        return self._c.request("POST", "/v1/pairing-tokens", _clean({"userId": user_id, "displayName": display_name}))


class _Connections(_Resource):
    def list(self) -> JsonList:
        """Connected phones of this project."""
        found: JsonList = self._c.request("GET", "/v1/connections")["connections"]
        return found

    def revoke(self, user_id: str) -> Json:
        """Disconnect every phone of this user, for example when the user is removed."""
        return self._c.request("POST", "/v1/connections/revoke", {"userId": user_id})


def verify_webhook(raw_body: Union[bytes, str], signature: Optional[str], secret: str, *, tolerance: float = 300, now: Optional[float] = None) -> Json:
    """Check a webhook and return the event. Pass the RAW request body and the `desk2app-signature` header.

    Raises Desk2AppError when the signature is missing, wrong or older than `tolerance` seconds.
    """
    if not signature:
        raise Desk2AppError(400, "missing_signature", "Missing desk2app-signature header")
    raw = raw_body.encode() if isinstance(raw_body, str) else bytes(raw_body)
    parts = dict(p.strip().split("=", 1) for p in signature.split(",") if "=" in p)
    try:
        ts = int(parts["t"])
        given = parts["v1"]
    except (KeyError, ValueError):
        raise Desk2AppError(400, "bad_signature", "Malformed signature header") from None
    if abs((time.time() if now is None else now) - ts) > tolerance:
        raise Desk2AppError(400, "stale_signature", "Signature timestamp outside tolerance")
    want = hmac.new(secret.encode(), f"{ts}.".encode() + raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(want.encode(), given.encode()):
        raise Desk2AppError(400, "bad_signature", "Invalid signature")
    event: Json = json.loads(raw)
    return event
