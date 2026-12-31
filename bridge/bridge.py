#!/usr/bin/env python3
import asyncio
import json
import logging
import os
import socket
import time
from typing import Any, Dict

from aiohttp import web
from pylutron_caseta.smartbridge import Smartbridge

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("lutron-bridge")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SECRETS_PATH = os.path.join(BASE_DIR, "lutron_secrets.json")

BRIDGE_ID = "wajo357-lutron-bridge"
HTTP_PORT = 5064
UDP_PORT = 5065
CMD_HOLD_SECONDS = 6.0
OFFLINE_THRESHOLD = 6

cmd_semaphore = asyncio.Semaphore(4)
smartbridge: Smartbridge | None = None
device_cache: Dict[str, Dict[str, Any]] = {}
last_cmd_ts: Dict[str, float] = {}
fail_count = 0
bridge_online = False
start_time = time.time()


def load_secrets() -> Dict[str, Any]:
    if not os.path.exists(SECRETS_PATH):
        raise FileNotFoundError(f"Missing {SECRETS_PATH}. Run pair_lutron.py first.")
    with open(SECRETS_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def normalize_lutron_device(dev: Dict[str, Any]) -> Dict[str, Any] | None:
    dev_id = str(dev.get("device_id", ""))
    dev_type = str(dev.get("type", "")).lower()
    name = dev.get("name") or f"Lutron {dev_id}"
    zone = dev.get("zone")
    current_state = dev.get("current_state", -1)

    if "smartbridge" in dev_type or zone is None:
        return None

    if "dimmer" in dev_type or dev_type in ("walldimmer", "plugindimmer", "caseta_dimmer"):
        category = "dimmer"
    elif "switch" in dev_type or dev_type in ("wallswitch", "outdoorplug"):
        category = "switch"
    elif "fan" in dev_type:
        category = "fan"
    elif "shade" in dev_type or "serena" in dev_type or "triathlon" in dev_type:
        category = "shade"
    else:
        category = "dimmer"

    level = int(current_state) if isinstance(current_state, (int, float)) and current_state >= 0 else 0
    is_on = level > 0

    entry: Dict[str, Any] = {
        "id": dev_id,
        "zone": str(zone),
        "name": name,
        "category": category,
        "model": dev.get("model") or "Caseta",
        "serial": str(dev.get("serial") or dev_id),
        "switch": "on" if is_on else "off",
        "level": level,
        "online": bridge_online,
        "updated_at": time.time(),
    }

    if category == "fan":
        fan_speed = dev.get("fan_speed") or ("Off" if level == 0 else "Medium")
        entry["fanSpeed"] = str(fan_speed)
    elif category == "shade":
        entry["shadeState"] = "open" if level >= 95 else ("closed" if level <= 5 else "partially open")
        if dev.get("battery") is not None:
            entry["battery"] = int(dev["battery"])

    return entry


def refresh_cache_from_bridge(ignore_cmd_hold: bool = False) -> None:
    if not smartbridge:
        return
    now = time.time()
    raw_devices = smartbridge.get_devices()
    for dev_id, raw in raw_devices.items():
        norm = normalize_lutron_device(raw)
        if not norm:
            continue
        sid = norm["id"]
        if not ignore_cmd_hold and (now - last_cmd_ts.get(sid, 0.0)) < CMD_HOLD_SECONDS:
            prev = device_cache.get(sid)
            if prev:
                norm["switch"] = prev["switch"]
                norm["level"] = prev["level"]
                if "fanSpeed" in prev:
                    norm["fanSpeed"] = prev["fanSpeed"]
                if "shadeState" in prev:
                    norm["shadeState"] = prev["shadeState"]
        device_cache[sid] = norm


def on_lutron_push(device_id: str) -> None:
    if not smartbridge:
        return
    raw = smartbridge.get_devices().get(device_id)
    if not raw:
        return
    norm = normalize_lutron_device(raw)
    if not norm:
        return

    sid = norm["id"]
    now = time.time()
    if (now - last_cmd_ts.get(sid, 0.0)) < CMD_HOLD_SECONDS:
        return
    device_cache[sid] = norm
    log.debug("LEAP push update: %s (%s) -> switch=%s level=%s", norm["name"], sid, norm["switch"], norm["level"])


async def connect_lutron_loop(secrets: Dict[str, Any]) -> None:
    global smartbridge, fail_count, bridge_online
    while True:
        try:
            log.info("Connecting to Lutron LEAP bridge at %s...", secrets["bridge_ip"])
            sb = Smartbridge.create_tls(
                secrets["bridge_ip"],
                secrets["keyfile"],
                secrets["certfile"],
                secrets["ca_certs"],
            )
            await asyncio.wait_for(sb.connect(), timeout=10.0)
            smartbridge = sb
            bridge_online = True
            fail_count = 0

            refresh_cache_from_bridge(ignore_cmd_hold=True)
            for dev_id in list(sb.get_devices().keys()):
                sb.add_subscriber(dev_id, lambda did=dev_id: on_lutron_push(did))

            log.info("Lutron LEAP connected (%d controllable devices synced).", len(device_cache))

            while True:
                await asyncio.sleep(30.0)
                if not sb.is_connected():
                    raise ConnectionError("Lutron LEAP socket disconnected")
                refresh_cache_from_bridge(ignore_cmd_hold=False)

        except Exception as exc:
            fail_count += 1
            log.warning("Lutron LEAP error (fail_count=%d/%d): %s", fail_count, OFFLINE_THRESHOLD, exc)
            if fail_count >= OFFLINE_THRESHOLD:
                bridge_online = False
                for item in device_cache.values():
                    item["online"] = False
            if smartbridge:
                try:
                    await smartbridge.close()
                except Exception:
                    pass
                smartbridge = None
            await asyncio.sleep(min(5 * fail_count, 30))


async def execute_lutron_command(device_id: str, command: str, value: Any) -> None:
    async with cmd_semaphore:
        if not smartbridge or not smartbridge.is_connected():
            log.warning("Cannot execute %s on %s: Lutron bridge disconnected", command, device_id)
            return

        for attempt in range(2):
            try:
                if command == "on":
                    target_lvl = int(value) if value is not None else 100
                    await smartbridge.set_value(device_id, target_lvl)
                elif command == "off":
                    await smartbridge.turn_off(device_id)
                elif command == "setLevel":
                    lvl = max(0, min(100, int(value)))
                    await smartbridge.set_value(device_id, lvl)
                elif command == "setFanSpeed":
                    await smartbridge.set_fan(device_id, str(value))
                elif command == "open":
                    await smartbridge.raise_cover(device_id)
                elif command == "close":
                    await smartbridge.lower_cover(device_id)
                elif command == "pause":
                    await smartbridge.stop_cover(device_id)
                elif command == "refresh":
                    refresh_cache_from_bridge(ignore_cmd_hold=True)
                return
            except Exception as exc:
                log.warning("Command %s for %s attempt %d failed: %s", command, device_id, attempt + 1, exc)
                await asyncio.sleep(0.3)


async def handle_health(request: web.Request) -> web.Response:
    return web.json_response({
        "status": "ok" if bridge_online else "degraded",
        "bridge_id": BRIDGE_ID,
        "lutron_connected": bridge_online,
        "fail_count": fail_count,
        "device_count": len(device_cache),
        "uptime_sec": int(time.time() - start_time),
    })


async def handle_devices(request: web.Request) -> web.Response:
    return web.json_response({
        "bridge_id": BRIDGE_ID,
        "online": bridge_online,
        "devices": list(device_cache.values()),
    })


async def handle_command(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Invalid JSON"}, status=400)

    device_id = str(payload.get("device_id", ""))
    command = str(payload.get("command", ""))
    value = payload.get("value")

    if not device_id or not command:
        return web.json_response({"ok": False, "error": "Missing device_id or command"}, status=400)

    last_cmd_ts[device_id] = time.time()
    cached = device_cache.get(device_id)
    if cached:
        if command == "on":
            lvl = int(value) if value is not None else (cached.get("level") or 100)
            cached["switch"] = "on"
            cached["level"] = lvl if lvl > 0 else 100
        elif command == "off":
            cached["switch"] = "off"
            cached["level"] = 0
        elif command == "setLevel":
            lvl = max(0, min(100, int(value)))
            cached["level"] = lvl
            cached["switch"] = "on" if lvl > 0 else "off"

    asyncio.create_task(execute_lutron_command(device_id, command, value))
    return web.json_response({"ok": True, "device_id": device_id, "command": command})


class UdpDiscoveryProtocol(asyncio.DatagramProtocol):
    def __init__(self, http_port: int):
        self.http_port = http_port
        self.transport = None

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data: bytes, addr):
        msg = data.decode("utf-8", errors="ignore").strip()
        if "DISCOVER_LUTRON_BRIDGE" in msg or "M-SEARCH" in msg:
            reply = json.dumps({
                "service": "lutron-bridge",
                "bridge_id": BRIDGE_ID,
                "http_port": self.http_port,
            }).encode("utf-8")
            self.transport.sendto(reply, addr)


async def main() -> None:
    secrets = load_secrets()
    http_port = int(secrets.get("http_port", HTTP_PORT))
    udp_port = int(secrets.get("udp_port", UDP_PORT))

    loop = asyncio.get_running_loop()

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.bind(("0.0.0.0", udp_port))
    await loop.create_datagram_endpoint(lambda: UdpDiscoveryProtocol(http_port), sock=sock)
    log.info("UDP discovery beacon listening on :%d", udp_port)

    asyncio.create_task(connect_lutron_loop(secrets))

    app = web.Application()
    app.router.add_get("/health", handle_health)
    app.router.add_get("/api/devices", handle_devices)
    app.router.add_post("/api/command", handle_command)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", http_port)
    await site.start()
    log.info("HTTP bridge API listening on :%d", http_port)

    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
