# labcat

labcat watches a Linux home server and sends you an alert when something's
wrong. I built it because pm2, Docker and systemd restart crashed things
quietly, give up on crash loops without telling anyone, and nothing was
watching my disks, RAID array or drive health until something actually broke.

It only sends alerts. It never restarts or changes anything on the host.

## Running it

```sh
curl -O https://raw.githubusercontent.com/chrvs7/labcat/main/docker-compose.yml
curl -o config.yaml https://raw.githubusercontent.com/chrvs7/labcat/main/config.example.yaml
docker compose up -d
```

The compose file runs labcat next to a read-only Docker socket proxy. To run it
as a systemd service instead (needed for the pm2, systemd, tailscale and
wireguard checks), or to set up SMART in Docker, see [docs/install.md](docs/install.md).

## Config

A minimal `config.yaml`:

```yaml
host_name: homelab

notify:
  targets:
    - url: ${DISCORD_WEBHOOK_URL}

checks:
  http:
    - name: jellyfin
      url: http://localhost:8096/health
```

Checks for things the host actually has (RAID, SMART, Docker, pm2, systemd and
so on) turn themselves on, and disk and system checks always run. Targets are [Apprise](https://github.com/caronc/apprise) URLs, so
Discord, ntfy, Telegram, Slack, email and most other things work. Secrets come
from the environment as `${NAME}`. `labcat init` writes a starter config from
what it finds on the machine, and `labcat check-config` tells you what will run.
Every option is in [docs/config.md](docs/config.md).

## How it works

Each check runs on its own interval and returns OK, WARN, CRIT or UNKNOWN for
each thing it looks at. A small state engine decides what's worth a message: it
alerts after a problem shows up twice in a row, repeats every 30 minutes while
it lasts, and sends one recovery when it's fixed. UNKNOWN (a tool is missing, a
command timed out) gets logged but never alerts. Results go into SQLite for 30
days, which is what the optional weekly summary is built from.

```
[homelab] CRIT raid md0 degraded (1/2 disks), failed: sdb
[homelab] OK raid md0 recovered after 42m
```

Checks: disk, system, raid, smart, docker, pm2, systemd, http, tcp, ping,
command, tailscale, wireguard, minecraft and jellyfin. You can add your own,
see [docs/writing-a-check.md](docs/writing-a-check.md).

## License

MIT
