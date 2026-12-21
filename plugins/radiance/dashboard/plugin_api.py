"""Radiance fleet backend for the Hermes dashboard/desktop plugin.

Mounted at /api/plugins/radiance/ when the `radiance` plugin is enabled:

* ``GET  /fleet``            — live fleet snapshot (models, states, load progress, cards)
* ``POST /admin``            — ``{"action": "load|unload|park|pin|unpin", "model": "<id>"}``

The desktop pane talks to these instead of the Radiance port directly: the
endpoint/key come from the same Hermes config/env resolution the provider uses,
and no browser-origin/CORS decision leaks into the Radiance server config.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Optional

try:
    from fastapi import APIRouter, HTTPException
    from pydantic import BaseModel
except Exception:  # local syntax/import tests outside the dashboard
    class APIRouter:  # type: ignore
        def __init__(self, *_a, **_k): pass
        def get(self, *_a, **_k): return lambda fn: fn
        def post(self, *_a, **_k): return lambda fn: fn
    class HTTPException(Exception):  # type: ignore
        def __init__(self, status_code=500, detail=""): self.status_code, self.detail = status_code, detail
    class BaseModel:  # type: ignore
        pass

router = APIRouter()

DEFAULT_BASE_URL = "http://127.0.0.1:8000/v1"
ACTIONS = {"load", "unload", "park", "pin", "unpin"}


def _read_env(name: str) -> str:
    try:
        from hermes_cli.config import get_env_value_prefer_dotenv
        return (get_env_value_prefer_dotenv(name) or "").strip()
    except Exception:
        return (os.environ.get(name) or "").strip()


def _server_root() -> str:
    base = _read_env("RADIANCE_BASE_URL")
    if not base:
        try:
            from hermes_cli.config import load_config
            cfg = (load_config() or {}).get("model")
            if isinstance(cfg, dict) and cfg.get("provider") in ("radiance", "radience"):
                base = str(cfg.get("base_url") or "").strip()
        except Exception:
            base = ""
    base = (base or DEFAULT_BASE_URL).rstrip("/")
    for suffix in ("/api/v1", "/v1"):
        if base.endswith(suffix):
            base = base[: -len(suffix)].rstrip("/")
            break
    return base


def _request(method: str, url: str, payload: Optional[dict] = None, timeout: float = 10.0):
    headers = {"Accept": "application/json"}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    key = _read_env("RADIANCE_API_KEY")
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode()
        try:
            return resp.status, json.loads(raw)
        except json.JSONDecodeError:
            return resp.status, raw


@router.get("/fleet")
def fleet() -> dict:
    root = _server_root()
    try:
        status, body = _request("GET", root + "/admin/fleet")
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        return {"ok": False, "endpoint": root, "error": f"unreachable: {exc}"}
    if status >= 400:
        return {"ok": False, "endpoint": root, "error": f"HTTP {status}", "detail": body}
    return {"ok": True, "endpoint": root, "fleet": body}


class AdminBody(BaseModel):
    action: str
    model: str = ""


@router.post("/admin")
def admin(body: AdminBody) -> dict:
    action = (body.action or "").strip().lower()
    model = (body.model or "").strip()
    if action not in ACTIONS | {"reload"}:
        raise HTTPException(400, f"action must be one of {sorted(ACTIONS | {'reload'})}")
    if action != "reload" and not model:
        raise HTTPException(400, "model is required except for 'reload'")
    root = _server_root()
    if action == "reload":
        url = f"{root}/admin/reload"
    else:
        url = f"{root}/admin/models/{urllib.parse.quote(model, safe='')}/{action}"
    try:
        status, result = _request("POST", url, payload={}, timeout=120 if action in ("load", "pin") else 10)
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read().decode())
        except Exception:
            detail = exc.strerror
        raise HTTPException(exc.code, detail) from exc
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        # A read timeout doesn't cancel placement. Never replay a load automatically.
        if action in ("load", "pin") and isinstance(getattr(exc, "reason", exc), TimeoutError):
            return {"ok": False, "unconfirmed": True, "action": action, "model": model}
        raise HTTPException(502, f"unreachable: {exc}") from exc
    return {"ok": status < 400, "action": action, "model": model, "result": result}
