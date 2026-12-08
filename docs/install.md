# Installing

There are two ways to run labcat. Docker is the easy one. Run it as a systemd
service instead if you want the pm2, systemd, tailscale or wireguard checks,
because those tools live on the host and a container can't see them.

## Docker

```sh
mkdir labcat && cd labcat
curl -O https://raw.githubusercontent.com/chrvs7/labcat/main/docker-compose.yml
curl -o config.yaml https://raw.githubusercontent.com/chrvs7/labcat/main/config.example.yaml
# put secrets in .env, e.g. DISCORD_WEBHOOK_URL=discord://...
docker compose up -d
docker compose logs -f labcat
```

A few things are different inside the container:

- **Disks.** The compose file mounts the host's `/` at `/host`, read-only. List
  your filesystems under it in the config: `mounts: [/host, /host/mnt/media]`.
  Alerts will name them by those paths.
- **Docker.** labcat talks to Docker through
  [docker-socket-proxy](https://github.com/Tecnativa/docker-socket-proxy), which
  only allows reading containers. It never gets the real socket.
- **SMART.** Uncomment `cap_add` and `devices` in the compose file and list your
  drives. SATA drives need `SYS_RAWIO`. NVMe drives also need `SYS_ADMIN`,
  since the kernel treats reading their health log as an admin command. Without
  it the smart check reports UNKNOWN for them instead of a fake "healthy".
- **Time zone.** Set `TZ` in `.env` so the summary goes out when you expect.

## pip and systemd

```sh
sudo python3 -m venv /opt/labcat
sudo /opt/labcat/bin/pip install "labcat[minecraft] @ git+https://github.com/chrvs7/labcat"
sudo mkdir -p /etc/labcat
sudo /opt/labcat/bin/labcat -c /etc/labcat/config.yaml init
sudo /opt/labcat/bin/labcat -c /etc/labcat/config.yaml check-config
```

`labcat init` looks at the machine (filesystems, md arrays, drives, containers,
listening ports, which tools are installed) and writes a config that runs as-is.
Go through it and delete what you don't care about. Put secrets in
`/etc/labcat/env` as `NAME=value` lines and refer to them as `${NAME}`.

Then install the service:

```sh
sudo curl -o /etc/systemd/system/labcat.service \
  https://raw.githubusercontent.com/chrvs7/labcat/main/packaging/labcat.service
sudo systemctl daemon-reload
sudo systemctl enable --now labcat
journalctl -u labcat -f
```

The unit runs as root, because smartctl and `wg` need it, but drops every
capability except the few those tools use. The comments in the unit say which
is for what. History goes to `/var/lib/labcat/labcat.db`.

pm2 runs one daemon per user, so tell labcat whose to check, and where pm2 is
if you installed node with nvm:

```yaml
checks:
  pm2:
    user: chris
    bin: /home/chris/.nvm/versions/node/v22.11.0/bin/pm2
```

## What each check needs

| check | needs |
|---|---|
| disk, system, raid | nothing special |
| smart | `smartctl` and root (SYS_RAWIO, plus SYS_ADMIN for NVMe) |
| docker | the Docker API, ideally through the socket proxy |
| pm2 | `pm2` on the host, run as its owner |
| systemd | systemd on the host |
| tailscale | the `tailscale` CLI |
| wireguard | `wg` and root (NET_ADMIN) |
| ping | `ping` |
| minecraft | `pip install "labcat[minecraft]"` (already in the Docker image) |

Checks set to `enabled: auto` skip themselves with one log line when their tool
is missing.

## Making sure you hear about it when labcat dies

Set `heartbeat.url` to a push URL from healthchecks.io or an Uptime Kuma push
monitor. labcat calls it every 5 minutes, and that service alerts you when the
calls stop.

## Trying it out

`labcat test-notify` sends a test message to every target. To see a real alert,
stop a container that's running with a restart policy and wait two check
intervals:

```
[homelab] CRIT docker web exited (exit code 137)
[homelab] OK docker web recovered after 2m
```
