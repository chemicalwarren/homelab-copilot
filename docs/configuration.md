# Configuration reference

Copy [deploy/config.example.yaml](https://github.com/chemicalwarren/homelab-copilot/blob/main/deploy/config.example.yaml) to `/etc/homelab-copilot/config.yaml` or pass `--config`. Environment variables override the file:

| Variable | Effect |
| --- | --- |
| `HOMELAB_CONFIG` | Path to the YAML file. |
| `HOMELAB_HOST` | Bind address. Defaults to `127.0.0.1`. |
| `HOMELAB_PORT` | Bind port. Defaults to `8787`. |
| `HOMELAB_DB` | SQLite path. |
| `HOMELAB_AUTH_TOKEN` | If set, `Authorization: Bearer` is required on `/api/*`. |
| `XAI_API_KEY` | Enables Grok when `ai.enabled` is true and `ai.provider` is `grok`. |
| `PIHOLE_PASSWORD` | Pi-hole v6 password or app password. |
| `PIHOLE_API_TOKEN` | Pi-hole v5 `auth` token, used when v6 is not present. |
| `HOMEBRIDGE_USERNAME` / `HOMEBRIDGE_PASSWORD` | homebridge-config-ui-x login. |
| `NTFY_TOKEN` | Optional ntfy bearer token. |
| `HOMELAB_WEBHOOK_TOKEN` | Optional webhook bearer token. |

Leave secrets unset rather than writing them into YAML.

## server

- `host`, `port`: where uvicorn listens.
- `public_url`: optional URL placed in the ntfy `Click` header. It is not sent to Grok.

## database

- `path`: SQLite file. Parent directories are created.
- `retention_days`: resolved alerts, snapshots, and cache rows older than this are deleted. Open alerts are kept.

## poll_interval_seconds

How often the background loop collects. `0` collects once at startup and then waits. `homelab-copilot check` always collects once and exits.

## ai

- `enabled`: default `false`. When false, explanations stay on the machine.
- `provider`: `grok` or `mock`. `mock` never uses the network.
- `api`: `responses` (default, `POST /v1/responses`) or `chat` (`POST /v1/chat/completions`). Both use `base_url`, which defaults to `https://api.x.ai/v1`.
- `model`: defaults to `grok-4.7`.
- `cache_ttl_seconds`: how long a redacted prompt can reuse a reply.
- `timeout_seconds`: HTTP timeout for the API call.

If `enabled` is true, `provider` is `grok`, and `XAI_API_KEY` is missing, the mock provider is used and the dashboard says so.

## collectors

Each collector has `enabled`. Disabled collectors are omitted, which is different from a skipped collector (enabled, but the service is not there).

### system

`disk_path` (default `/`) and `cpu_sample_seconds`. Temperature comes from `vcgencmd measure_temp` and otherwise from `/sys/class/thermal`. Throttle flags come from `vcgencmd get_throttled`. On a machine without those tools the rest of the sample still succeeds.

### systemd

`units` is the list passed to `systemctl show`. A unit whose `LoadState` is not `loaded` is ignored, so a Pi-hole unit on a laptop does not raise an alert. Loaded units that are not `active` are listed in `systemd.inactive_units`.

### apt

Runs `apt list --upgradable` and `apt-mark showhold`. No root is required for a read. If `apt` is missing the collector is skipped.

### pihole

`base_url` is the origin, such as `http://127.0.0.1`. A trailing `/admin` is stripped.

v6: `POST /api/auth` with the password, then `GET /api/stats/summary` and `GET /api/dns/blocking` with the `sid` header. v5: `GET /admin/api.php?summaryRaw` when v6 returns 404. A connection error is a skip. A rejected password is an error, because the service is there.

### homebridge

`base_url` includes the UI port, usually `http://127.0.0.1:8581`. The collector logs in to `/api/auth/login` when both username and password are set, then reads `/api/status/homebridge`, the node version, and `/api/plugins`. `incompatible_node_majors` flags Node majors known to be a poor fit. Unknown node version is not treated as incompatible.

### tailscale

Runs `tailscale status --json`. `KeyExpiry` of `0001-01-01` means the key does not expire. Offline peer hostnames are exposed to rules as `tailscale.offline_peers`. Those names are redacted before they can leave the machine.

### docker

Off by default. Uses `docker ps -a --format '{{json .}}'`. A missing binary is a skip. Containers whose status contains `unhealthy` increment `docker.unhealthy_count`.

## rules_file

Path to a YAML file with a top-level `rules` list. When omitted, the packaged file `src/homelab_copilot/data/rules.yaml` is used.

A metric rule:

```yaml
- id: disk_high
  title: Disk is filling up
  metric: system.disk_percent
  operator: gt          # gt, gte, lt, lte, eq, neq
  threshold: 85
  severity: warning     # info, warning, critical
  cooldown_seconds: 3600
  for: 5m              # optional. 30s, 5m, 1h, or seconds. Brief spikes stay pending.
  message: "Disk is {value}% full (threshold {threshold}%)."
```

An each-rule fires once per string in a list:

```yaml
- id: tailscale_peer_offline
  title: Tailscale peer {item} is offline
  kind: each
  items: tailscale.offline_peers
  severity: warning
  cooldown_seconds: 3600
  message: "Tailscale peer {item} is offline."
```

`{value}`, `{threshold}`, `{item}`, `{metric}`, and `{operator}` are substituted. Unknown placeholders are left as written. A missing metric skips the rule. A `null` value skips it too, so a host with no temperature sensor does not alert.

Cooldown applies after a notification. While an alert stays open, further samples update the message and do not notify again. After it resolves, a new occurrence inside the cooldown reopens the row quietly.

`for` is a sustained-condition window. The current sample can match, but the alert opens only after every snapshot in that duration still matches. A missing metric resets the window. History comes from the SQLite snapshots table. The packaged CPU and memory rules use `for: 5m`. Temperature uses `for: 3m`. Other default rules stay single-sample. `homelab-copilot check` collects once, so a brand-new database will not open a `for` rule until later samples fill the window.

## notify

ntfy posts to `{base_url}/{topic}` with a severity priority. The webhook posts JSON. Both redact the title, message, and subject. A notifier error is logged and does not fail the collection. Demo mode does not send notifications.

### quiet_hours

Quiet hours skip ntfy and webhook delivery. The alert still opens on the dashboard, and the audit log records `notify.suppressed`.

```yaml
notify:
  quiet_hours:
    enabled: true
    start: "22:00"
    end: "07:00"
    timezone: UTC
    allow_critical: true
```

`start` and `end` are local `HH:MM` in `timezone` (an IANA name such as `UTC`). A window may cross midnight. `allow_critical` defaults to true, so a critical alert still notifies overnight. Set it to false to silence critical alerts as well. Quiet hours default to off.

## Commands

```bash
homelab-copilot serve --config /etc/homelab-copilot/config.yaml
homelab-copilot check          # exit 1 when a critical alert is open
homelab-copilot check --json
homelab-copilot explain --rule pihole_gravity_stale
homelab-copilot demo
homelab-copilot export-preview --out site
```

`--demo` on `serve`, `check`, and `explain` forces the mock provider and a throwaway database, so it cannot write demo alerts into a real history file.
