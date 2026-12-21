# hermes-radiance-plugin

Hermes Agent integration for the [Radiance](https://radiance.stilldeadco.de)
inference server (local AMD-GPU/CPU engine, OpenAI-compatible, one port for a
whole model fleet) — the Hermes counterpart of reins' `radiance` provider.

## Hermes Desktop

Click the status ribbon to manage models without leaving chat. Select **Open pane** to keep the fleet visible alongside your conversation.

| Docked fleet pane | Ribbon and quick controls |
| --- | --- |
| ![Radiance fleet pane with two GPUs and five models](docs/screenshots/fleet-pane.png) | ![Ribbon and quick controls showing qwen4-iq6r loading at 31%, with 9.85 of 31.53 GB read](docs/screenshots/quick-controls.png) |

## Plugin packages

Two Hermes plugins live in this repo:

| Package | Installs to | Gives Hermes |
|---|---|---|
| `model-providers/radiance/` | `~/.hermes/plugins/model-providers/radiance/` | A `radiance` model-provider profile: shows in `hermes model` / `/model`, live model picker from `/v1/models`, per-model **context length** (`max_model_len`), **reasoning-effort ladder** from `capabilities.reasoning_efforts`, **vision default** from `capabilities.image`, no-auth loopback key handling (`RADIANCE_API_KEY` optional). |
| `plugins/radiance/` | `~/.hermes/plugins/radiance/` | Four tools in the `radiance` toolset: `radiance_embed`, `radiance_rerank`, `radiance_fleet` (live residency/wait/queue/VRAM snapshot) and `radiance_model_admin` (`load` / `unload` / `park` / `pin` / `unpin` one model) — parity with reins' `reins providers fleet` / `/radiance`. A `pre_api_request` hook fires an async warm-load when a turn targets a cold/parked model (reins-style selection load), and `dashboard/plugin_api.py` exposes the fleet REST backend (`/api/plugins/radiance/{fleet,admin}`) for the desktop UI. |
| desktop half | `~/.hermes/desktop-plugins/radiance/plugin.js` | Live **Radiance fleet pane** (right dock): per-model residency with **load phase + byte progress bar**, wait reason, pins, per-card VRAM bars, and inline load/park/unload/pin buttons — plus a statusbar chip showing the active model's state. |

## Retrieval and inspection

* `radiance_embed` takes an embedding `model` and `input` (array of texts).
  It returns full indexed vectors, so keep batches small.
* `radiance_rerank` takes a reranker `model`, `query`, `documents` and optional
  `top_n` (zero or omitted means all). Scores refer to the original zero-based indexes.
  Both retrieval calls go directly to Radiance, not through the chat model.
* `radiance_fleet` accepts an optional resident `model` to inspect placement,
  context, concurrency, prefix cache and KV groups without loading a cold model.
* `radiance_model_admin` with `action: reload_check` validates `candidate` YAML
  (up to 1 MiB, no secrets) and lists physical and virtual models. It never writes
  the file. `reload` separately applies the server's **on-disk** configuration.

Set `RADIANCE_BASE_URL` for a non-default server when chatting with another
provider. The plugin only inherits `model.base_url` for Radiance.

Run tests with `python -B -m unittest discover -s tests`.

## Wire details (reins-parity behavior)

* Reasoning: Hermes' effort is clamped onto each model's published
  `reasoning_efforts` ladder and sent as top-level `reasoning_effort`
  (Radiance maps effort -> thinking token budgets server-side via
  `reasoning-effort-map`/`reasoning-effort-budgets`). Disable = the ladder's
  `none` level, else `chat_template_kwargs.enable_thinking: false`.
* Cold model: the first API request of a turn fires `POST /admin/models/<id>/load`
  in the background (60 s dedupe) so placement + progress show immediately.

## Install

[Download the latest release](https://github.com/oguska/hermes-radiance-plugin/releases/latest) and extract it, or clone this repository. Use Hermes 1.0.8 or newer. The installer replaces the Radiance plugin directories and sets the Radiance provider URL (override with `RADIANCE_INSTALL_URL`). See [network access and permissions](plugins/radiance/README.md#data-and-permissions).

```sh
./install.sh          # install both packages and enable the tools plugin
```

Restart any running Hermes app/gateway so the profile and tools load.

## Configure

```yaml
# ~/.hermes/config.yaml
model:
  default: qwen3.8-flashnext-uncensored   # any id from the Radiance fleet
  provider: radiance
  base_url: http://127.0.0.1:8000/v1      # omit to use the default endpoint
```

`~/.hermes/.env` (both optional, loopback needs neither):

```
RADIANCE_BASE_URL=http://127.0.0.1:8000/v1   # default
RADIANCE_API_KEY=                        # only if the server was started with an api-key
```

The provider keeps working with the historic `provider: radience` spelling
(registered as an alias).

## Gotchas

* `plugins/radiance/dashboard/` needs BOTH `manifest.json` (with `"api": "plugin_api.py"`) and
  the router file, and `plugins.enabled` must explicitly list `radiance` — the dashboard web
  server mounts `/api/plugins/radiance/*` only when both hold, at startup. Missing either:
  the pane shows "Radiance unreachable..." and the console logs
  `[radiance] poll ERR: 404 {"detail":"Not Found"}` (raw curl gets 401 instead — auth runs
  before routing, don't be fooled). Editing the router or toggling plugins still requires
  `hermes gateway restart`.
* Desktop plugin (`desktop-plugins/radiance/plugin.js`) hot-reloads on save; import `jsx`
  from `react/jsx-runtime`, not from `@hermes/plugin-sdk`.

## Design notes

* The profile's `base_url` is intentionally empty: a loopback `base_url`
  would map **every** `127.0.0.1` endpoint to Radiance in URL→provider
  inference and break local-server detection for Ollama/llama.cpp/vLLM
  (same reasoning as Hermes' built-in `lmstudio` profile). The default
  endpoint is supplied via the `runtime_base_url` hook instead.
* Catalog reads are TTL-cached (30 s); hot-path hooks (reasoning clamp,
  vision default) answer from cache only and never block on the network.
* Radiance loads models on demand and parks them on TTL/idle — a cold or
  parked model is normal. `radiance_model_admin load` warms one explicitly;
  the server always owns the final placement/drain decision.

## Verify

```sh
hermes plugins list | grep radiance
hermes chat -q "Reply with exactly: PONG"     # routes via the radiance profile
```
