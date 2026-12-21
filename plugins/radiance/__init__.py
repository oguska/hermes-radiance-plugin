"""Radiance fleet tools for Hermes.

Companion to the ``radiance`` model-provider plugin (same repo): the provider
profile drives inference; these two tools expose the server's fleet admin API
so the agent can see and steer model residency the way reins'
``reins providers fleet`` / ``/radiance`` does.

* ``radiance_fleet`` — read-only fleet snapshot: version/uptime, per-model
  state (cold/waiting/loading/resident/parked/failed), wait reason, load
  phase + byte progress, in-flight/waiting counts, pins, VRAM per card.
* ``radiance_model_admin`` — one lifecycle action on one physical model:
  load | unload | park | pin | unpin. Radiance owns the final scheduling and
  drain decision; unload/park refuse models with queued work, and pinned
  models must be unpinned first.

Endpoint resolution: ``RADIANCE_BASE_URL`` (``~/.hermes/.env`` preferred),
else the configured ``model.base_url`` when it is an http(s) URL, else
``http://127.0.0.1:8000/v1``. Admin routes accept any base form; the tools
normalize to the server root. ``RADIANCE_API_KEY`` is sent as a bearer key
only when set (loopback admin routes are keyless).
"""

from __future__ import annotations

import json
import logging
import os
import threading
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

logger = logging.getLogger(__name__)

TOOLSET = "radiance"
DEFAULT_BASE_URL = "http://127.0.0.1:8000/v1"
ACTIONS = ("load", "unload", "park", "pin", "unpin")
SERVER_ACTIONS = ("reload",)  # server-level: no model required
_TIMEOUT_S = 15.0
_warm_lock = threading.Lock()
_warm_last: dict[str, float] = {}

RADIANCE_FLEET_SCHEMA: dict[str, Any] = {
    "name": "radiance_fleet",
    "description": (
        "Show the Radiance inference server's live fleet state: server version/uptime and, per "
        "model, residency state (cold, waiting, loading, resident, parked, failed), the wait "
        "reason, load phase and byte progress, in-flight/waiting queue depth, pinned flag and "
        "VRAM charge per GPU card, plus per-card free/total VRAM. Read-only; use it before and "
        "after radiance_model_admin to confirm what the server actually did. A parked model is "
        "normal idle policy, not an error — the next request restores it under server policy."
    ),
    "parameters": {"type": "object", "properties": {}, "required": []},
}

RADIANCE_MODEL_ADMIN_SCHEMA: dict[str, Any] = {
    "name": "radiance_model_admin",
    "description": (
        "Run one Radiance fleet lifecycle action on one physical model "
        "(model id exactly as listed in /v1/models or radiance_fleet). load warms a cold/parked "
        "model onto its GPUs (can take tens of seconds; the call returns once accepted — poll "
        "radiance_fleet for progress); unload frees its memory; park releases most VRAM while "
        "keeping restorable state; pin/unpin protects a model from idle eviction / makes room "
        "scheduling possible again. unload/park refuse models with active or queued work, and a "
        "pinned model must be unpin'ed first. Radiance owns the final scheduling decision; the "
        "result reports what the server said, not a claim that memory moved. 'reload' is "
        "server-level (applies pending fleet-YAML changes; omit model)."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": list(ACTIONS) + list(SERVER_ACTIONS), "description": "Lifecycle action."},
            "model": {"type": "string", "description": "Exact model id from the Radiance fleet (omit for 'reload')."},
        },
        "required": ["action"],
    },
}


def _read_env(name: str) -> str:
    try:
        from hermes_cli.config import get_env_value_prefer_dotenv

        return (get_env_value_prefer_dotenv(name) or "").strip()
    except Exception:
        return (os.environ.get(name) or "").strip()


def _server_root() -> str:
    """Admin root (no /v1): RADIANCE_BASE_URL > config model.base_url > default."""
    base = _read_env("RADIANCE_BASE_URL")
    if not base:
        try:
            from hermes_cli.config import load_config

            model_cfg = (load_config() or {}).get("model")
            if isinstance(model_cfg, dict):
                base = str(model_cfg.get("base_url") or "").strip()
        except Exception:
            base = ""
    base = (base or DEFAULT_BASE_URL).rstrip("/")
    for suffix in ("/api/v1", "/v1"):
        if base.endswith(suffix):
            base = base[: -len(suffix)].rstrip("/")
            break
    return base


def _api_key() -> str:
    return _read_env("RADIANCE_API_KEY")


def _request(method: str, url: str, payload: dict | None = None, timeout: float = _TIMEOUT_S):
    """Return (status, parsed_json_or_text). Raises urllib errors to the caller."""
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    key = _api_key()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode()
        try:
            return resp.status, json.loads(raw)
        except json.JSONDecodeError:
            return resp.status, raw


def _fleet_snapshot():
    """GET /admin/fleet -> (ok, data_or_error)."""
    root = _server_root()
    try:
        status, body = _request("GET", root + "/admin/fleet", timeout=10.0)
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        return False, {"error": f"cannot reach Radiance server at {root}: {exc}", "endpoint": root}
    if status >= 400:
        return False, {"error": f"HTTP {status} from {root}/admin/fleet", "detail": body}
    return True, body


def _model_line(card: dict) -> dict:
    line = {
        "id": card.get("id"),
        "state": card.get("state"),
        "in_flight": card.get("in_flight", 0),
        "waiting": card.get("waiting", 0),
        "pinned": bool(card.get("pinned")),
    }
    for src, dst in (
        ("waiting_for", "waiting_for"), ("doing", "doing"), ("error", "error"),
        ("tp", "tp"), ("load_progress", "load_progress"),
        ("charge_bytes_per_card", "charge_bytes_per_card_gib"),
    ):
        val = card.get(src)
        if val is not None:
            line[dst] = (round(val / (1 << 30), 2) if dst.endswith("_gib") and isinstance(val, (int, float)) else val)
    return line


def handle_fleet(args: dict, **kw) -> str:
    ok, data = _fleet_snapshot()
    if not ok:
        return json.dumps({"ok": False, **data})
    models = [_model_line(m) for m in data.get("models", []) if isinstance(m, dict)]
    out = {
        "ok": True,
        "endpoint": _server_root(),
        "server_version": data.get("version"),
        "uptime_s": round(float(data.get("uptime_s") or 0)),
        "models": models,
        "cards": data.get("cards", []),
        "warm_up": data.get("warm_up"),
    }
    if data.get("host"):
        out["host"] = {
            k: round((v or 0) / (1 << 30), 2)
            for k, v in data["host"].items() if isinstance(v, (int, float))
        } | {"unit": "GiB"}
    return json.dumps(out, ensure_ascii=False)


def handle_admin(args: dict, **kw) -> str:
    action = str(args.get("action") or "").strip().lower()
    model = str(args.get("model") or "").strip()
    if action not in ACTIONS + SERVER_ACTIONS:
        return json.dumps({"ok": False, "error": f"unknown action {action!r}; use one of {', '.join(ACTIONS + SERVER_ACTIONS)}"})
    if not model and action not in SERVER_ACTIONS:
        return json.dumps({"ok": False, "error": "model is required (exact id from radiance_fleet)"})
    root = _server_root()
    if action in SERVER_ACTIONS:
        url = f"{root}/admin/{action}"
    else:
        url = f"{root}/admin/models/{urllib.parse.quote(model, safe='')}/{action}"
    try:
        status, body = _request("POST", url, payload={})
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read().decode())
        except Exception:
            detail = exc.strerror
        return json.dumps({"ok": False, "action": action, "model": model,
                           "error": f"HTTP {exc.code} from {url}", "detail": detail})
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        return json.dumps({"ok": False, "action": action, "model": model,
                           "error": f"cannot reach Radiance server at {root}: {exc}"})
    result: dict[str, Any] = {"ok": status < 400, "action": action, "model": model, "http_status": status}
    if isinstance(body, dict):
        result["server_says"] = {k: v for k, v in body.items() if k != "models"}
    # Ground the mutation in observed state: what does the fleet show for this model now.
    ok_fleet, fleet = _fleet_snapshot()
    if ok_fleet and isinstance(fleet, dict):
        if action in SERVER_ACTIONS:
            result["server_says"] = {**(result.get("server_says") or {}),
                                     "version": fleet.get("version"), "uptime_s": round(float(fleet.get("uptime_s") or 0))}
        else:
            now = next((m for m in fleet.get("models", []) if isinstance(m, dict) and m.get("id") == model), None)
            result["model_state_now"] = _model_line(now) if now else "not_in_fleet"
    else:
        result["model_state_now"] = "unknown (fleet snapshot failed)"
    return json.dumps(result, ensure_ascii=False)


def _warm_hook(provider: str = "", model: str = "", base_url: str = "", **_kw) -> None:
    """pre_api_request: selecting/sending to a cold Radiance model starts its load right away.

    Mirrors reins' behavior (a cold physical model selection triggers an async admin load):
    the server will load it for the request anyway, but firing the admin POST at the FIRST
    api attempt means placement starts before the request body finishes assembling, and the
    TUI/pane fleet view flips to `loading` with progress immediately. Fire-and-forget: any
    failure is invisible to the turn (the request path stays the source of truth). Deduped
    per model for 60 s so retries/agentic loops never spam the endpoint.
    """
    global _warm_last
    import time as _time

    prov = str(provider or "").strip().lower()
    if prov not in ("radiance", "radience") or not model:
        return
    now = _time.monotonic()
    with _warm_lock:
        if now - _warm_last.get(str(model), 0.0) < 60.0:
            return
        _warm_last[str(model)] = now
    def _fire() -> None:
        try:
            ok, data = _fleet_snapshot()
            if not ok or not isinstance(data, dict):
                return
            card = next((m for m in data.get("models", []) if isinstance(m, dict) and m.get("id") == model), None)
            if card and str(card.get("state")) in ("cold", "parked"):
                _request("POST", f"{_server_root()}/admin/models/{urllib.parse.quote(str(model), safe='')}/load", payload={})
        except Exception as exc:
            logger.debug("radiance warm-load hint for %s failed: %s", model, exc)
    threading.Thread(target=_fire, daemon=True).start()


def register(ctx) -> None:
    """Plugin entry point — called by the Hermes plugin loader."""
    ctx.register_tool(
        name="radiance_fleet", toolset=TOOLSET, schema=RADIANCE_FLEET_SCHEMA,
        handler=handle_fleet, check_fn=lambda: True, emoji="🔆",
    )
    ctx.register_tool(
        name="radiance_model_admin", toolset=TOOLSET, schema=RADIANCE_MODEL_ADMIN_SCHEMA,
        handler=handle_admin, check_fn=lambda: True, emoji="🔆",
    )
    ctx.register_hook("pre_api_request", _warm_hook)


__all__ = ["register", "handle_fleet", "handle_admin"]
