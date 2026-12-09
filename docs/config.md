# Config reference

Generated from `src/labcat/config.py` by `python -m labcat.configdoc`. Don't edit
it by hand: a test fails when it's out of date.

Any value can be `${NAME}` to read it from the environment. Unknown keys are an
error, so a typo doesn't quietly turn a check off. `enabled: auto` turns a check on
only if this host can run it, and logs one line when it can't.

## top level

| key | type | default | notes |
|---|---|---|---|
| `host_name` | str | see notes | Shown at the start of every alert. Defaults to the machine's hostname. |

## notify

Where alerts go and how often.

| key | type | default | notes |
|---|---|---|---|
| `targets` | list | `[]` | A list, each item with the keys under `notify.targets`. Alert destinations. With none, alerts only show up in labcat's log. |
| `cooldown_minutes` | int | `30` | While something stays broken, repeat the alert this often. |
| `fail_threshold` | int | `2` | Failures in a row before alerting, and OKs in a row before recovering. |
| `mute` | list of str | `[]` | Alert keys to never send, like "disk./" or "docker.*". The key is the alert title after the status, with a dot after the check name. Still logged and kept in history. |

## notify.targets

| key | type | default | notes |
|---|---|---|---|
| `url` | str | required | An Apprise URL, like discord://id/token or ntfy://topic. Use ${VAR} for secrets. |
| `min_severity` | warn or crit | `warn` | Only send alerts at this level or worse. Recoveries follow the alert they close. |
| `crit_ping` | str or none | none | Discord only: who to mention on CRIT alerts, like "@everyone" or "<@&role_id>". |

## notify.summary

A periodic message with uptime, restarts, disk growth and alerts. Needs history.

| key | type | default | notes |
|---|---|---|---|
| `enabled` | bool | `false` |  |
| `cron` | str | `0 18 * * SUN` | When to send it, as a 5 field cron in the host's time zone. |

## history

Every result and alert is kept in SQLite for the summary.

| key | type | default | notes |
|---|---|---|---|
| `enabled` | bool | `true` |  |
| `path` | path | `labcat.db` | Relative paths are from the working directory (/data in the Docker image). |
| `retention_days` | int | `30` | Results older than this are deleted. |

## heartbeat

Pings a dead man's switch (healthchecks.io, an Uptime Kuma push monitor...) so you hear about it when labcat itself stops.

| key | type | default | notes |
|---|---|---|---|
| `url` | str or none | none | URL to GET every interval. Off when empty. |
| `interval` | int | `300` | Seconds between runs. |

## checks

Every check. List style ones (http, tcp...) need a unique name each.

| key | type | default | notes |
|---|---|---|---|
| `http` | list | `[]` | A list, each item with the keys under `checks.http`. |
| `tcp` | list | `[]` | A list, each item with the keys under `checks.tcp`. |
| `ping` | list | `[]` | A list, each item with the keys under `checks.ping`. |
| `command` | list | `[]` | A list, each item with the keys under `checks.command`. |
| `minecraft` | list | `[]` | A list, each item with the keys under `checks.minecraft`. |
| `jellyfin` | list | `[]` | A list, each item with the keys under `checks.jellyfin`. |
| `plugins` | mapping | `{}` | Checks from other packages, keyed by entry point name. See docs/writing-a-check.md. |

## checks.disk

Space used on each filesystem.

| key | type | default | notes |
|---|---|---|---|
| `enabled` | bool or auto | `true` |  |
| `interval` | int | `300` | Seconds between runs. |
| `mounts` | auto or list of str or section | `auto` | auto finds every writable filesystem on a block device. A list entry can be a path, or {path, warn, crit} to give that mount its own thresholds. |
| `warn` | float | `80` | Percent used. |
| `crit` | float | `90` | Percent used. |

## checks.system

CPU, memory, load and CPU temperature.

| key | type | default | notes |
|---|---|---|---|
| `enabled` | bool | `true` |  |
| `interval` | int | `60` | Seconds between runs. |
| `cpu_warn` | float | `95` | Percent, averaged over the interval. Busy is fine, so this only warns. |
| `memory_warn` | float | `90` |  |
| `memory_crit` | float | `95` |  |
| `load_warn` | float | `2.0` | 5 minute load average divided by the number of cores. |
| `temp_warn` | float | `85` | Celsius, hottest CPU sensor. Drives are covered by smart. |
| `temp_crit` | float | `95` |  |

## checks.raid

Linux md arrays from /proc/mdstat: degraded, failed disks, rebuilds.

| key | type | default | notes |
|---|---|---|---|
| `enabled` | bool or auto | `auto` |  |
| `interval` | int | `60` | Seconds between runs. |

## checks.smart

Drive health from smartctl. Needs root, or SYS_RAWIO in Docker (and SYS_ADMIN for NVMe drives).

| key | type | default | notes |
|---|---|---|---|
| `enabled` | bool or auto | `auto` |  |
| `interval` | int | `3600` | SMART data changes slowly, and some drives spin up to answer. |
| `devices` | auto or list of str | `auto` | auto uses smartctl --scan. |
| `timeout` | float | `30` | Seconds. |
| `temp_warn` | int | `50` | Celsius, for SATA drives. |
| `temp_crit` | int | `60` |  |
| `nvme_temp_warn` | int | `70` | NVMe drives run a lot hotter than spinning disks, and that's normal. |
| `nvme_temp_crit` | int | `80` |  |

## checks.docker

Stopped containers, restart loops and containers unhealthy for too long.

| key | type | default | notes |
|---|---|---|---|
| `enabled` | bool or auto | `auto` |  |
| `interval` | int | `60` | Seconds between runs. |
| `host` | str | see notes | Defaults to $DOCKER_HOST, then the local socket. Point it at a read-only socket proxy. |
| `watch` | all or list of str | `all` | Container names. Listed containers alert when they're missing. |
| `ignore` | list of str | `[]` |  |
| `restart_alert` | int | `3` | Restarts within an hour that count as a restart loop. |
| `unhealthy_minutes` | int | `5` | How long a health check can fail before alerting. |

## checks.pm2

Errored, stopped and crash looping pm2 apps.

| key | type | default | notes |
|---|---|---|---|
| `enabled` | bool or auto | `auto` |  |
| `interval` | int | `60` | Seconds between runs. |
| `bin` | str | `pm2` | Full path if pm2 isn't on the PATH, which is usual with nvm under systemd. |
| `user` | str or none | none | pm2 runs one daemon per user. When labcat runs as root, the user to check. |
| `watch` | all or list of str | `all` |  |
| `ignore` | list of str | `[]` |  |
| `restart_alert` | int | `3` | Restarts within an hour that count as a restart loop. |

## checks.systemd

Failed units, inactive units you care about, and restart loops.

| key | type | default | notes |
|---|---|---|---|
| `enabled` | bool or auto | `auto` |  |
| `interval` | int | `60` | Seconds between runs. |
| `units` | list of str | `[]` | Units that should always be active. |
| `any_failed` | bool | `true` | Also alert on any unit on the host that ends up failed. |
| `restart_alert` | int | `3` | Restarts within an hour that count as a restart loop. |

## checks.tailscale

This node's connection and key expiry, plus peers that should stay online.

| key | type | default | notes |
|---|---|---|---|
| `enabled` | bool or auto | `auto` |  |
| `interval` | int | `120` | Seconds between runs. |
| `peers` | list of str | `[]` | Peer hostnames that should always be online. |
| `key_expiry_days` | int | `14` | Warn this many days before the node key expires. |

## checks.wireguard

Tunnels whose last handshake is too old. wg show needs root or NET_ADMIN.

| key | type | default | notes |
|---|---|---|---|
| `enabled` | bool or auto | `auto` |  |
| `interval` | int | `60` | Seconds between runs. |
| `peers` | list | `[]` | A list, each item with the keys under `checks.wireguard.peers`. Peers to watch, as name and public_key. Empty watches every peer with persistent-keepalive set, since those tunnels are meant to stay up. |
| `handshake_minutes` | int | `5` | Active tunnels re-handshake every 2 minutes. |

## checks.wireguard.peers

| key | type | default | notes |
|---|---|---|---|
| `name` | str | required | Shows up in alerts. Has to be unique within this list. |
| `public_key` | str | required |  |

## checks.http

GET a URL and check the status code, a keyword and response time.

| key | type | default | notes |
|---|---|---|---|
| `name` | str | required | Shows up in alerts. Has to be unique within this list. |
| `url` | str | required |  |
| `interval` | int | `60` | Seconds between runs. |
| `timeout` | float | `10` | Seconds. |
| `expect_status` | int | `200` |  |
| `keyword` | str or none | none | Text the response body has to contain. |
| `warn_ms` | int or none | none |  |
| `verify_tls` | bool | `true` |  |

## checks.tcp

Checks that a port accepts connections.

| key | type | default | notes |
|---|---|---|---|
| `name` | str | required | Shows up in alerts. Has to be unique within this list. |
| `host` | str | required |  |
| `port` | int | required |  |
| `interval` | int | `60` | Seconds between runs. |
| `timeout` | float | `5` | Seconds. |

## checks.ping

ICMP ping, for packet loss and round trip time.

| key | type | default | notes |
|---|---|---|---|
| `name` | str | required | Shows up in alerts. Has to be unique within this list. |
| `host` | str | required |  |
| `interval` | int | `60` | Seconds between runs. |
| `count` | int | `3` |  |
| `warn_ms` | float or none | none |  |
| `warn_loss` | float | `50` | Percent. Losing one packet out of a few is common on wifi. |

## checks.command

Runs a command. Exit 0 is OK, 1 WARN, 2 CRIT, 3 UNKNOWN, like Nagios plugins. The first line of output becomes the alert message.

| key | type | default | notes |
|---|---|---|---|
| `name` | str | required | Shows up in alerts. Has to be unique within this list. |
| `run` | str or list of str | required | A string is split like a shell would, but isn't run through one. |
| `interval` | int | `300` | Seconds between runs. |
| `timeout` | float | `30` | Seconds. |

## checks.minecraft

Java server status ping. Catches frozen servers whose port is still open. Needs the minecraft extra: pip install "labcat[minecraft]".

| key | type | default | notes |
|---|---|---|---|
| `name` | str | required | Shows up in alerts. Has to be unique within this list. |
| `host` | str | required |  |
| `port` | int | `25565` |  |
| `interval` | int | `60` | Seconds between runs. |
| `timeout` | float | `5` | Seconds. |

## checks.jellyfin

Jellyfin's health endpoint, and failed scheduled tasks like library scans.

| key | type | default | notes |
|---|---|---|---|
| `name` | str | required | Shows up in alerts. Has to be unique within this list. |
| `url` | str | required |  |
| `api_key` | str or none | none | Optional. With one, failed scheduled tasks alert too. |
| `interval` | int | `300` | Seconds between runs. |
| `timeout` | float | `10` | Seconds. |
