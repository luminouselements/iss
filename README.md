# ISS Meshtastic Alert

`iss.py` polls the public Where the ISS at API, calculates the ISS distance
from a configured location, and sends a compact alert to a Meshtastic node
over TCP when the location is in range.

## Requirements

- Python 3.10 or newer
- Network access to `api.wheretheiss.at`
- A reachable Meshtastic TCP interface

## Install

From the repository root in PowerShell:

```powershell
cd iss
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` before running. The example enables dry-run mode so the script
prints a message without contacting a Meshtastic node.

## Configuration

The script loads `.env` from the `iss` directory. Process environment variables
override values loaded from that file.

| Variable | Default | Description |
| --- | --- | --- |
| `ISS_API_URL` | Where the ISS at API URL | HTTPS API endpoint; credentials are rejected |
| `ISS_TARGET_NAME` | `Tampa, FL` | Label shown in alerts |
| `ISS_TARGET_LAT` | `27.9506` | Target latitude |
| `ISS_TARGET_LON` | `-82.4572` | Target longitude |
| `ISS_USE_FOOTPRINT` | `false` | Use half the API footprint as the range |
| `ISS_RADIUS_MILES` | `400` | Radius used when footprint mode is off; finite positive values only |
| `ISS_REQUIRE_VISIBILITY` | `daylight` | Exact ISS visibility value; empty disables it |
| `ISS_MAX_GROUND_SUN_ALT` | `-3.0` | Maximum ground Sun altitude; empty disables the filter |
| `ISS_STATE_FILE` | `iss_state.json` | State path; relative paths use the script directory |
| `ISS_COOLDOWN_SECONDS` | `2700` | Minimum seconds between alerts |
| `ISS_NODE_HOST` | `127.0.0.1` | Meshtastic TCP hostname or address |
| `ISS_CHANNEL_INDEX` | `0` | Meshtastic channel index |
| `ISS_DRY_RUN` | `false` | Print alerts instead of sending them |

Boolean values accept `true`, `false`, `1`, `0`, `yes`, `no`, `on`, or `off`.

For `ISS_RADIUS_MILES` and `--radius`/`--radius-miles`, the minimum is
greater than `0` miles. There is no configured maximum; any finite positive
radius is accepted.

## Run

```powershell
.venv\Scripts\python iss.py
```

Use `--channel` to override `ISS_CHANNEL_INDEX` for one run:

```powershell
.venv\Scripts\python iss.py --channel 3
```

Use `--radius` (or `--radius-miles`) to override `ISS_RADIUS_MILES`, and
`--node-host` to override `ISS_NODE_HOST` for one run:

```powershell
.venv\Scripts\python iss.py --radius 500 --node-host 192.0.2.10
```

Use `--cooldown` to override `ISS_COOLDOWN_SECONDS` for one run:

```powershell
.venv\Scripts\python iss.py --cooldown 90
```

The script exits with status `0` when it completes without an alert or when an
alert is skipped. It exits with status `1` for API, Meshtastic, or state errors
and status `2` for invalid configuration.

The state file prevents duplicate alerts during a pass and enforces the
cooldown. It is updated atomically. When the ISS leaves range, the pass state
is reset.

## Run from cron

Create the log directory, then edit the account's crontab:

```sh
mkdir -p /home/luminous/logs
crontab -e
```

The following entry runs the check every two minutes:

```cron
*/2 * * * * /usr/bin/timeout 45 /usr/bin/flock -n /tmp/meshtastic-node.lock /usr/bin/python3 /home/luminous/scripts/iss_alert.py >> /home/luminous/logs/iss_alert.log 2>&1
```

This example assumes the script is installed as
`/home/luminous/scripts/iss_alert.py`. If the repository filename is kept,
replace `iss_alert.py` with `iss.py`.

The command uses absolute paths so cron does not depend on its limited `PATH`.
`timeout 45` stops a hung run after 45 seconds. `flock -n` skips the run when
another Meshtastic process holds the shared lock, preventing concurrent
transmissions. The log directory must be writable by the cron account.

The script loads `.env` from its own directory, so keep `.env` beside
`iss_alert.py` (or `iss.py`) on the server. Use the virtual environment's
Python path instead of `/usr/bin/python3` if dependencies are installed in a
virtual environment.

### Logging

The cron entry appends both standard output and standard error to
`/home/luminous/logs/iss_alert.log`. Normal status output includes a timestamp,
distance, range, ISS visibility, ground Sun altitude, and whether the ISS is in
range. API, configuration, state, and Meshtastic errors are also written there.

View recent entries or follow the log:

```sh
tail -n 50 /home/luminous/logs/iss_alert.log
tail -f /home/luminous/logs/iss_alert.log
```

The log directory and file should be readable only by the cron account and
administrators. For example:

```sh
install -d -m 750 /home/luminous/logs
touch /home/luminous/logs/iss_alert.log
chmod 640 /home/luminous/logs/iss_alert.log
```

Because the cron entry appends to a single file, configure log rotation on the
server if it is expected to run for long periods. An optional `logrotate`
configuration is:

```text
/home/luminous/logs/iss_alert.log {
    weekly
    rotate 8
    compress
    missingok
    notifempty
    copytruncate
}
```

Review logs before sharing them; they can include target coordinates, node
addresses, local paths, and exception details.

## Example alert

The message is formatted as a compact seven-line payload. Values below are
illustrative:

```text
🛰️ Int'l Space Station
📍 38.1234 -76.5432
🛣️ 328 mi 🧭N⬆️
🪂 261 mi
🔦 lit
🌆 civil twilight
🔗 [NASA](https://orbitalradar.com/iss-tracker)
```

The compass bearing label displays the direction first, followed by its
arrow emoji. The eight labels are:

```text
N⬆️  NE↗️  E➡️  SE↘️  S⬇️  SW↙️  W⬅️  NW↖️
```

## Security

- Keep `.env`, `iss_state.json`, and virtual environments out of source control.
- Use dry-run mode while validating configuration.
- Restrict Meshtastic TCP access to trusted hosts. The TCP connection is not
  authenticated or encrypted by this script.
- Run the script only on a trusted network segment and use a firewall to limit
  access to the node.
- Review the [project security guidance](./SECURITY.md) before deployment.

## Validation

```powershell
python -m py_compile iss.py
python -m unittest discover -s tests -v
```
