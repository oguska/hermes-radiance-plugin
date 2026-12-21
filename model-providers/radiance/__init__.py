"""Radiance provider profile for Hermes.

Radiance (https://radiance.stilldeadco.de) is a local inference engine for
AMD GPUs (and CPU fallback) that serves OpenAI-compatible chat behind one
port, with several models resident/cold/parked under one fleet.

What this profile adds over the generic ``custom`` route:

* Live catalog as the source of truth — ``/v1/models`` publishes per model
  ``max_model_len``, ``capabilities`` (chat/tools/image/reasoning and the
  advertised ``reasoning_efforts`` ladder) and residency ``state``. The
  profile feeds those into Hermes' context-length resolution, the reasoning
  clamp and the vision default instead of guessing.
* No-auth loopback: a local Radiance server needs no key; ``resolve_api_key_secret``
  hands back a placeholder (LM Studio precedent) so credential resolution never
  blocks, while ``RADIANCE_API_KEY`` is honoured for servers that set one.
* ``base_url`` is deliberately LEFT EMPTY: a loopback ``base_url`` would map
  every ``127.0.0.1``/``localhost`` endpoint to Radiance in URL->provider
  inference and disable local-server detection for Ollama, llama.cpp, vLLM
  and the like. The default endpoint is supplied through ``runtime_base_url``
  (``RADIANCE_BASE_URL`` env, else ``http://127.0.0.1:8000/v1``), which does
  not claim the host.

The alias ``radience`` keeps a config written with that spelling working.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request
from typing import Any

from providers import register_provider
from providers.base import ProviderProfile

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "http://127.0.0.1:8000/v1"
KEY_ENV = "RADIANCE_API_KEY"
URL_ENV = "RADIANCE_BASE_URL"
# Placeholder key so runtime/aux clients see a local no-auth server as
# configured; radiance on loopback ignores the Authorization header.
NOAUTH_PLACEHOLDER = "radiance-local"

_CATALOG_TTL_S = 30.0
_catalog_lock = threading.Lock()
# base_url -> (fetched_at_monotonic, {model_id: catalog card})
_catalog_cache: dict[str, tuple[float, dict[str, dict[str, Any]]]] = {}


def _read_env(name: str) -> str:
    """Env value preferring ~/.hermes/.env, without importing hermes_cli at module load."""
    try:
        from hermes_cli.config import get_env_value_prefer_dotenv

        return (get_env_value_prefer_dotenv(name) or "").strip()
    except Exception:
        return (os.environ.get(name) or "").strip()


def normalize_base_url(base_url: str) -> str:
    """Return Radiance's OpenAI-compatible runtime base URL (``.../v1``).

    Users paste either the server root or the ``/v1`` (or proxy-prefixed)
    form; normalize before the SDK appends ``/chat/completions``.
    """
    root = str(base_url or "").strip().rstrip("/")
    for suffix in ("/api/v1", "/v1"):
        if root.endswith(suffix):
            root = root[: -len(suffix)].rstrip("/")
            break
    if not root:
        return DEFAULT_BASE_URL
    return root + "/v1"


def _resolved_base(base_url: str = "") -> str:
    if base_url:
        return normalize_base_url(base_url)
    env = _read_env(URL_ENV)
    if env:
        return normalize_base_url(env)
    try:  # the endpoint the user actually chats at (model.base_url) beats the built-in default
        from hermes_cli.config import load_config

        model_cfg = (load_config() or {}).get("model")
        if isinstance(model_cfg, dict) and model_cfg.get("provider") in ("radiance", "radience") and str(model_cfg.get("base_url") or "").strip():
            return normalize_base_url(str(model_cfg["base_url"]))
    except Exception:
        pass
    return DEFAULT_BASE_URL


def _fetch_catalog(base: str, api_key: str, timeout: float = 6.0) -> dict[str, dict[str, Any]] | None:
    url = base.rstrip("/") + "/models"
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    if api_key and api_key != NOAUTH_PLACEHOLDER:
        req.add_header("Authorization", f"Bearer {api_key}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode())
    except Exception as exc:  # unreachable / auth / bad json all mean "no answer"
        logger.debug("radiance catalog probe %s failed: %s", url, exc)
        return None
    cards = data.get("data") if isinstance(data, dict) else data
    if not isinstance(cards, list):
        return None
    return {
        str(card.get("id")): card
        for card in cards
        if isinstance(card, dict) and card.get("id")
    }


def _catalog(base: str, api_key: str) -> dict[str, dict[str, Any]]:
    """TTL-cached catalog; a failed refresh keeps serving the last good answer."""
    key = base.rstrip("/")
    now = time.monotonic()
    with _catalog_lock:
        hit = _catalog_cache.get(key)
        if hit and now - hit[0] < _CATALOG_TTL_S:
            return hit[1]
        fresh = _fetch_catalog(key, api_key)
        if fresh is not None:
            _catalog_cache[key] = (now, fresh)
            return fresh
        return hit[1] if hit else {}


def _cached_catalog(base: str) -> dict[str, dict[str, Any]]:
    """Cache-only read for hot paths — never performs I/O."""
    try:
        return _catalog_cache.get(base.rstrip("/"), (0.0, {}))[1]
    except Exception:
        return {}


def _picker_catalog(force_refresh: bool = False) -> list[str] | None:
    """Provider-owned model-picker catalog (`ProviderProfile.picker_catalog`).

    This is REQUIRED, not an optimization: core's generic `_profile_live_catalog` only probes
    providers whose profile has a non-empty ``base_url`` AND a resolved key — ours is loopback
    no-auth with an intentionally empty ``base_url``, so without this hook the picker shows the
    (empty) curated list instead of the live fleet.
    """
    if force_refresh:
        with _catalog_lock:
            _catalog_cache.clear()
    cards = _catalog(_resolved_base(), _read_env(KEY_ENV))
    if not cards:
        return None
    ids = [
        mid for mid, card in cards.items()
        if (card.get("capabilities") or {}).get("chat", True) is not False
    ]
    return ids or None


class RadianceProfile(ProviderProfile):
    """Radiance: local fleet server whose catalog publishes context, efforts, vision."""

    def runtime_base_url(self, *, api_key: str, default: str, env_url: str) -> str:
        # The registry row mirrors base_url="" (loopback must not claim the
        # host), so this hook is the sole supplier of the default endpoint.
        if default:
            return normalize_base_url(default)
        return normalize_base_url(env_url or _read_env(URL_ENV) or DEFAULT_BASE_URL)

    def resolve_api_key_secret(self) -> tuple[str, str]:
        key = _read_env(KEY_ENV)
        return (key, "radiance-env") if key else (NOAUTH_PLACEHOLDER, "radiance-noauth")

    def fetch_models(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = 8.0,
    ) -> list[str] | None:
        base = _resolved_base(base_url or "")
        cards = _catalog(base, api_key or "")
        if not cards:
            return None
        # Radiance serves chat + embedding + image/video generation from one
        # port; the chat picker shows chat-capable models and keeps cards with
        # unknown capabilities (they may still answer).
        ids = [
            mid for mid, card in cards.items()
            if (card.get("capabilities") or {}).get("chat", True) is not False
        ]
        return ids or None

    def live_context_length(self, model: str, *, api_key: str = "", base_url: str = "") -> int | None:
        base = _resolved_base(base_url)
        card = _catalog(base, api_key).get(model)
        if not card:
            return None
        try:
            ctx = int(card.get("max_model_len") or 0)
        except (TypeError, ValueError):
            return None
        return ctx if ctx > 0 else None

    def _efforts_for(self, model: str) -> tuple[str, ...] | None:
        """Cache-only read of the model's published effort ladder; None = unknown."""
        if not model:
            return None
        card = _cached_catalog(_resolved_base()).get(model)
        if not card:
            return None
        caps = card.get("capabilities")
        if not isinstance(caps, dict):
            return None
        efforts = caps.get("reasoning_efforts")
        if isinstance(efforts, list) and efforts:
            return tuple(str(e) for e in efforts)
        return () if caps.get("reasoning") is False else None

    def supported_reasoning_efforts(self, model: str | None) -> tuple[str, ...] | None:
        # Hot path: answer from cache only, None (unknown) while cold.
        return self._efforts_for(model)

    def build_api_kwargs_extras(
        self, *, reasoning_config: dict | None = None, model: str | None = None, **context: Any,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Radiance-native reasoning: top-level ``reasoning_effort`` clamped onto the model's
        published ladder (server maps effort->thinking token budgets via its
        ``reasoning-effort-map``/``reasoning-effort-budgets`` model config). Disable = the
        ladder's ``none`` level when published, else llama.cpp's
        ``chat_template_kwargs.enable_thinking:false``. Unknown ladder -> the generic nested
        ``reasoning`` body (radiance ignores keys it does not model)."""
        if not isinstance(reasoning_config, dict) or not reasoning_config:
            return {}, {}
        from agent.reasoning_effort import clamp_effort, generic_nested_reasoning

        ladder = self._efforts_for(model or "")
        if not ladder:
            return generic_nested_reasoning(reasoning_config), {}
        if reasoning_config.get("enabled") is False:
            if "none" in ladder:
                return {}, {"reasoning_effort": "none"}
            return {"chat_template_kwargs": {"enable_thinking": False}}, {}
        effort = clamp_effort(reasoning_config.get("effort") or "medium", ladder)
        return {}, ({"reasoning_effort": effort} if effort else {})

    def default_vision_model(self) -> str | None:
        for mid, card in _cached_catalog(_resolved_base()).items():
            if (card.get("capabilities") or {}).get("image") is True:
                return mid
        return None

    def implicit_max_output_tokens(self, *, model: str | None = None, base_url: str = "") -> int | None:
        """Compaction reserves this much output headroom when no explicit max_tokens is set —
        same figure reins sizes Radiance models with (16384 incl. thinking). Wire unchanged:
        requests keep the server default; only Hermes' compaction threshold accounts for it."""
        return 16384

    def missing_credentials_hint(self) -> str:
        return (
            "Radiance is a local inference server; loopback endpoints need no API key. "
            f"Set {KEY_ENV} in ~/.hermes/.env only if the server was started with an api-key, "
            f"and {URL_ENV} to point Hermes at a non-default endpoint."
        )

    def probe_models(
        self, *, base_url: str, api_key: str | None = None, timeout: float = 5.0,
    ) -> tuple[list[str] | None, str, str] | None:
        # Host-matched relay probe (probe_api_models -> profile_for_host): answer from the
        # fleet catalog so the no-auth endpoint needs no generic-probe key gate.
        base = normalize_base_url(base_url)
        if not _catalog(base, api_key or ""):
            return None
        ids = [
            mid for mid, card in _catalog(base, api_key or "").items()
            if (card.get("capabilities") or {}).get("chat", True) is not False
        ]
        if not ids:
            return None
        return ids, base.rstrip("/") + "/models", base

    def invalidate_catalog_cache(self) -> None:
        with _catalog_lock:
            _catalog_cache.clear()


register_provider(RadianceProfile(
    name="radiance",
    aliases=("radience",),  # config written with this spelling keeps working
    display_name="Radiance",
    description="Radiance inference server (local AMD-GPU/CPU engine, OpenAI-compatible)",
    signup_url="https://radiance.stilldeadco.de",
    env_vars=(KEY_ENV, URL_ENV),
    base_url_env_var=URL_ENV,
    base_url="",  # loopback must not claim 127.0.0.1 in URL->provider inference
    api_mode="chat_completions",
    picker_catalog=_picker_catalog,  # required: generic live-probe path needs base_url+key
    relay_aware_catalog=True,  # our source owns endpoint resolution (env/config/default)
    supports_vision=True,  # fleet cards gate per-model; chat models here take image parts
    forwards_max_tokens=True,  # radiance honors max_tokens on auxiliary calls too
    default_aux_model="",  # empty = auxiliary calls reuse the main (local) model
))
