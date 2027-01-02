#!/usr/bin/env python3
import argparse
import json
import math
import os
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv
from meshtastic.tcp_interface import TCPInterface


if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")


SCRIPT_DIR = Path(__file__).resolve().parent
load_dotenv(SCRIPT_DIR / ".env")


@dataclass(frozen=True)
class Config:
    api_url: str
    target_name: str
    target_lat: float
    target_lon: float
    use_footprint: bool
    radius_miles: float
    require_visibility: str | None
    max_ground_sun_alt: float | None
    state_file: Path
    cooldown_seconds: int
    node_host: str
    channel_index: int
    dry_run: bool


@dataclass(frozen=True)
class IssData:
    latitude: float
    longitude: float
    altitude: float
    velocity: float
    footprint: float
    visibility: str
    solar_lat: float
    solar_lon: float


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default

    value = raw.strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be a boolean value")


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default

    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number") from exc
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    return value


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default

    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc


def _env_optional_float(name: str, default: float | None) -> float | None:
    raw = os.getenv(name)
    if raw is None:
        return default
    if not raw.strip():
        return None

    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number or empty") from exc
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    return value


def load_config(
    channel_index_override: int | None = None,
    radius_miles_override: float | None = None,
    node_host_override: str | None = None,
    cooldown_seconds_override: int | None = None,
) -> Config:
    api_url = os.getenv(
        "ISS_API_URL",
        "https://api.wheretheiss.at/v1/satellites/25544?units=miles",
    ).strip()
    parsed_url = urlparse(api_url)
    if parsed_url.scheme != "https" or not parsed_url.hostname:
        raise ValueError("ISS_API_URL must be an HTTPS URL")
    if parsed_url.username or parsed_url.password:
        raise ValueError("ISS_API_URL must not contain credentials")

    target_name = os.getenv("ISS_TARGET_NAME", "Tampa, FL").strip()
    if not target_name:
        raise ValueError("ISS_TARGET_NAME must not be empty")

    target_lat = _env_float("ISS_TARGET_LAT", 27.9506)
    target_lon = _env_float("ISS_TARGET_LON", -82.4572)
    if not -90 <= target_lat <= 90:
        raise ValueError("ISS_TARGET_LAT must be between -90 and 90")
    if not -180 <= target_lon <= 180:
        raise ValueError("ISS_TARGET_LON must be between -180 and 180")

    use_footprint = _env_bool("ISS_USE_FOOTPRINT", False)
    radius_miles = (
        radius_miles_override
        if radius_miles_override is not None
        else _env_float("ISS_RADIUS_MILES", 400.0)
    )
    if not math.isfinite(radius_miles):
        raise ValueError("ISS_RADIUS_MILES must be finite")
    if radius_miles <= 0:
        raise ValueError("ISS_RADIUS_MILES must be greater than zero")

    require_visibility = os.getenv("ISS_REQUIRE_VISIBILITY", "daylight")
    if require_visibility is not None:
        require_visibility = require_visibility.strip() or None

    max_ground_sun_alt = _env_optional_float("ISS_MAX_GROUND_SUN_ALT", -3.0)
    if max_ground_sun_alt is not None and not -90 <= max_ground_sun_alt <= 90:
        raise ValueError("ISS_MAX_GROUND_SUN_ALT must be between -90 and 90")

    state_file_raw = os.getenv("ISS_STATE_FILE", "iss_state.json").strip()
    if not state_file_raw:
        raise ValueError("ISS_STATE_FILE must not be empty")
    state_file = Path(state_file_raw).expanduser()
    if not state_file.is_absolute():
        state_file = SCRIPT_DIR / state_file
    state_file = state_file.resolve()

    cooldown_seconds = (
        cooldown_seconds_override
        if cooldown_seconds_override is not None
        else _env_int("ISS_COOLDOWN_SECONDS", 45 * 60)
    )
    if cooldown_seconds < 0:
        raise ValueError("ISS_COOLDOWN_SECONDS must not be negative")

    node_host = (
        node_host_override
        if node_host_override is not None
        else os.getenv("ISS_NODE_HOST", "127.0.0.1")
    ).strip()
    if not node_host:
        raise ValueError("ISS_NODE_HOST must not be empty")

    channel_index = (
        channel_index_override
        if channel_index_override is not None
        else _env_int("ISS_CHANNEL_INDEX", 0)
    )
    if channel_index < 0:
        raise ValueError("ISS_CHANNEL_INDEX must not be negative")

    return Config(
        api_url=api_url,
        target_name=target_name,
        target_lat=target_lat,
        target_lon=target_lon,
        use_footprint=use_footprint,
        radius_miles=radius_miles,
        require_visibility=require_visibility,
        max_ground_sun_alt=max_ground_sun_alt,
        state_file=state_file,
        cooldown_seconds=cooldown_seconds,
        node_host=node_host,
        channel_index=channel_index,
        dry_run=_env_bool("ISS_DRY_RUN", False),
    )


def haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return great-circle distance in statute miles between two coordinates."""
    r = 3958.8
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)

    a = (
        math.sin(dphi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    )
    a = min(1.0, max(0.0, a))
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def solar_altitude_deg(
    target_lat: float,
    target_lon: float,
    solar_lat: float,
    solar_lon: float,
) -> float:
    """Return Sun altitude at the target using the API subsolar point."""
    phi1, phi2 = math.radians(target_lat), math.radians(solar_lat)
    dlambda = math.radians(solar_lon - target_lon)
    cos_zenith = (
        math.sin(phi1) * math.sin(phi2)
        + math.cos(phi1) * math.cos(phi2) * math.cos(dlambda)
    )
    cos_zenith = min(1.0, max(-1.0, cos_zenith))
    return 90.0 - math.degrees(math.acos(cos_zenith))


def sky_phase(sun_alt_deg: float) -> str:
    """Return a human-readable label for local sky darkness."""
    if sun_alt_deg > 0:
        return "☀️ day"
    if sun_alt_deg > -6:
        return "🌅 civil twilight"
    if sun_alt_deg > -12:
        return "🌆 nautical twilight"
    if sun_alt_deg > -18:
        return "🌌 astro twilight"
    return "🌙 night"


def compass_bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> str:
    """Return 8-point compass direction from (lat1, lon1) toward (lat2, lon2)."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dlambda = math.radians(lon2 - lon1)

    x = math.sin(dlambda) * math.cos(phi2)
    y = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(dlambda)
    deg = (math.degrees(math.atan2(x, y)) + 360) % 360

    dirs = ["N⬆️", "NE↗️", "E➡️", "SE↘️", "S⬇️", "SW↙️", "W⬅️", "NW↖️"]
    return dirs[round(deg / 45) % 8]


def parse_iss_data(data: object) -> IssData:
    if not isinstance(data, dict):
        raise ValueError("ISS API response must be a JSON object")

    def finite_float(name: str) -> float:
        try:
            value = float(data[name])
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"ISS API field '{name}' must be a number") from exc
        if not math.isfinite(value):
            raise ValueError(f"ISS API field '{name}' must be finite")
        return value

    latitude = finite_float("latitude")
    longitude = finite_float("longitude")
    altitude = finite_float("altitude")
    velocity = finite_float("velocity")
    footprint = finite_float("footprint")
    solar_lat = finite_float("solar_lat")
    solar_lon = finite_float("solar_lon")

    if not -90 <= latitude <= 90:
        raise ValueError("ISS API latitude is out of range")
    if not -180 <= longitude <= 180:
        raise ValueError("ISS API longitude is out of range")
    if not -90 <= solar_lat <= 90:
        raise ValueError("ISS API solar latitude is out of range")
    if not -360 <= solar_lon <= 360:
        raise ValueError("ISS API solar longitude is out of range")
    if altitude < 0 or velocity < 0 or footprint < 0:
        raise ValueError("ISS API altitude, velocity, and footprint must not be negative")

    visibility = str(data.get("visibility", "unknown")).strip() or "unknown"
    return IssData(
        latitude=latitude,
        longitude=longitude,
        altitude=altitude,
        velocity=velocity,
        footprint=footprint,
        visibility=visibility,
        solar_lat=solar_lat,
        solar_lon=solar_lon,
    )


def load_state(state_file: Path) -> dict:
    default = {"in_range": False, "last_alert_ts": 0}
    try:
        with state_file.open("r", encoding="utf-8") as f:
            state = json.load(f)
    except FileNotFoundError:
        return default
    except (json.JSONDecodeError, OSError) as exc:
        print(f"[WARN] Could not read state file: {exc}", file=sys.stderr)
        return default

    if not isinstance(state, dict):
        print("[WARN] State file is not a JSON object; resetting it.", file=sys.stderr)
        return default

    in_range = state.get("in_range", False)
    last_alert_ts = state.get("last_alert_ts", 0)
    if not isinstance(in_range, bool):
        print("[WARN] Invalid in_range state; resetting it.", file=sys.stderr)
        return default
    if (
        type(last_alert_ts) not in {int, float}
        or not math.isfinite(float(last_alert_ts))
        or last_alert_ts < 0
    ):
        print("[WARN] Invalid last_alert_ts state; resetting it.", file=sys.stderr)
        return default

    return {"in_range": in_range, "last_alert_ts": last_alert_ts}


def save_state(state: dict, state_file: Path) -> None:
    state_file.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=state_file.parent,
            prefix=f".{state_file.name}-",
            suffix=".tmp",
            delete=False,
        ) as f:
            tmp_path = Path(f.name)
            json.dump(state, f, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, state_file)
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError as exc:
                print(f"[WARN] Could not remove temporary state file: {exc}", file=sys.stderr)


def truncate_utf8(message: str, max_bytes: int) -> str:
    encoded = message.encode("utf-8")
    if len(encoded) <= max_bytes:
        return message
    return encoded[:max_bytes].decode("utf-8", errors="ignore")


def format_alert_message(
    latitude: float,
    longitude: float,
    distance: float,
    bearing: str,
    altitude: float,
    visibility: str,
    phase: str,
) -> str:
    vis_label = "lit" if visibility == "daylight" else visibility
    return (
        "🛰️ Int'l Space Station\n"
        f"📍 {latitude:.4f}, {longitude:.4f}\n"
        f"🛣️ {distance:.0f} mi 🧭{bearing}\n"
        f"🪂 {altitude:.0f} mi\n"
        f"🔦 {vis_label}\n"
        f"{phase}\n"
        "🔗 [NASA](https://orbitalradar.com/iss-tracker)\n"
    )


def send_meshtastic(message: str, config: Config) -> None:
    message = truncate_utf8(message, 200)
    if config.dry_run:
        print(f"[DRY RUN] Would send ({len(message.encode('utf-8'))} bytes):\n{message}")
        return

    iface = None
    try:
        iface = TCPInterface(hostname=config.node_host)
        iface.sendText(message, channelIndex=config.channel_index)
        time.sleep(2)
        print(
            f"Sent alert ({len(message.encode('utf-8'))} bytes) "
            f"to {config.node_host} ch {config.channel_index}"
        )
    finally:
        if iface is not None:
            try:
                iface.close()
            except Exception as exc:
                print(f"[WARN] Could not close Meshtastic interface: {exc}", file=sys.stderr)


def parse_cli_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Check ISS range and send a Meshtastic alert."
    )
    parser.add_argument(
        "--channel",
        type=int,
        help="override ISS_CHANNEL_INDEX for this run",
    )
    parser.add_argument(
        "--radius",
        "--radius-miles",
        dest="radius",
        type=float,
        help="override ISS_RADIUS_MILES for this run",
    )
    parser.add_argument(
        "--node-host",
        help="override ISS_NODE_HOST for this run",
    )
    parser.add_argument(
        "--cooldown",
        type=int,
        help="override ISS_COOLDOWN_SECONDS for this run",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_cli_args(argv)
    try:
        config = load_config(
            channel_index_override=args.channel,
            radius_miles_override=args.radius,
            node_host_override=args.node_host,
            cooldown_seconds_override=args.cooldown,
        )
    except ValueError as exc:
        print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Configuration error: {exc}", file=sys.stderr)
        return 2

    try:
        resp = requests.get(config.api_url, timeout=10)
        resp.raise_for_status()
        iss_data = parse_iss_data(resp.json())
    except (requests.RequestException, ValueError, KeyError, TypeError, OverflowError) as exc:
        print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] API error: {exc}", file=sys.stderr)
        return 1

    dist = haversine_miles(
        config.target_lat,
        config.target_lon,
        iss_data.latitude,
        iss_data.longitude,
    )
    bearing = compass_bearing(
        config.target_lat,
        config.target_lon,
        iss_data.latitude,
        iss_data.longitude,
    )
    sun_alt = solar_altitude_deg(
        config.target_lat,
        config.target_lon,
        iss_data.solar_lat,
        iss_data.solar_lon,
    )
    phase = sky_phase(sun_alt)
    threshold = (iss_data.footprint / 2.0) if config.use_footprint else config.radius_miles

    now_ts = int(time.time())
    state = load_state(config.state_file)
    currently_in_range = dist <= threshold

    print(
        f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] "
        f"Dist: {dist:.1f} mi ({bearing}) | Threshold: {threshold:.1f} mi | "
        f"ISS: {iss_data.visibility} | "
        f"{config.target_name} Sun: {sun_alt:.1f} deg ({phase}) | "
        f"InRange: {currently_in_range}"
    )

    if not currently_in_range:
        if state["in_range"]:
            state["in_range"] = False
            try:
                save_state(state, config.state_file)
            except (OSError, TypeError, ValueError) as exc:
                print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] State error: {exc}", file=sys.stderr)
                return 1
            print("ISS exited range; state reset.")
        return 0

    if state["in_range"]:
        print("Already alerted for this pass. Skipping.")
        return 0

    if (now_ts - state["last_alert_ts"]) < config.cooldown_seconds:
        print("Cooldown active. Skipping.")
        return 0

    if config.require_visibility and iss_data.visibility != config.require_visibility:
        print(
            f"ISS visibility '{iss_data.visibility}' != "
            f"'{config.require_visibility}'. Skipping."
        )
        return 0

    if (
        config.max_ground_sun_alt is not None
        and sun_alt > config.max_ground_sun_alt
    ):
        print(
            f"Ground sky too bright (Sun alt {sun_alt:.1f} deg > "
            f"{config.max_ground_sun_alt} deg). Skipping."
        )
        return 0

    msg = format_alert_message(
        iss_data.latitude,
        iss_data.longitude,
        dist,
        bearing,
        iss_data.altitude,
        iss_data.visibility,
        phase,
    )

    try:
        send_meshtastic(msg, config)
    except Exception as exc:
        print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Meshtastic error: {exc}", file=sys.stderr)
        return 1

    state["in_range"] = True
    state["last_alert_ts"] = now_ts
    try:
        save_state(state, config.state_file)
    except (OSError, TypeError, ValueError) as exc:
        print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] State error: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
