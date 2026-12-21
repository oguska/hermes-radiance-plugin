# Radiance Fleet for Hermes

Monitor a Radiance server from Hermes Desktop. Click the status ribbon for GPU memory, model load progress and quick actions, or open the docked pane for temperature, power and queue details.

## Setup

Use Hermes 1.0.8 or later and a running Radiance server. Enable `radiance` in Hermes and enable its Desktop surface in Capabilities → Plugins. Restart the gateway to mount the dashboard routes. The default endpoint is `http://127.0.0.1:8000/v1`. Set `RADIANCE_BASE_URL` and, when required, `RADIANCE_API_KEY` through Hermes. Use HTTPS for remote servers.

The catalog package contains the tools, hook, dashboard API and Desktop UI. For the separate chat model provider, see the [full installation instructions](https://github.com/oguska/hermes-radiance-plugin#install).

## Data and permissions

- `radiance_fleet` reads server and GPU state. The desktop UI polls fleet status every two seconds while mounted.
- `radiance_model_admin` can load, unload, park, pin or unpin models, send candidate YAML for validation, or reload the server's on-disk configuration. Keep secrets out of candidate YAML. These actions can affect other users of the server.
- `radiance_embed` and `radiance_rerank` send the supplied text to the configured Radiance server. Results return to the calling agent.
- The `pre_api_request` hook checks model residency on a background thread for Radiance turns and may start loading a cold or parked model. Requests are deduplicated for 60 seconds per model.

The plugin reads endpoint and optional bearer credentials through Hermes configuration or environment variables. Use only a trusted endpoint. It does not run shell commands, store credentials, or send usage analytics.
