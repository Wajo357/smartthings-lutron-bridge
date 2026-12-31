# SmartThings Lutron Caséta Local LEAP Bridge & Edge Driver

> **Disclaimer:** This is an unofficial community integration and is not affiliated with, endorsed by, or supported by Lutron Electronics Co., Inc. or Samsung SmartThings.

Run your Lutron Caséta Smart Bridge (`L-BDG2` or `L-BDGPRO2`) **100% locally** inside SmartThings so your SmartThings Routines execute locally on your hub (with the local house icon) and zero cloud latency.

## Quick Links
- **GitHub Repository:** [https://github.com/Wajo357/smartthings-lutron-bridge](https://github.com/Wajo357/smartthings-lutron-bridge)
- **SmartThings Edge Driver Channel:** [Install via SmartThings Channel (`9ad14999-5920-49e0-a3ee-38141d82f5d6`)](https://smartthings.com/invite/WnllK5ZN382K/channels/9ad14999-5920-49e0-a3ee-38141d82f5d6)
- **Edge Driver Source Code:** [`edge-driver/`](https://github.com/Wajo357/smartthings-lutron-bridge/tree/main/edge-driver)
- **Raspberry Pi LEAP Bridge Source Code:** [`bridge/`](https://github.com/Wajo357/smartthings-lutron-bridge/tree/main/bridge)
- **License:** [MIT License](https://github.com/Wajo357/smartthings-lutron-bridge/blob/main/LICENSE)

## Features
- **Works with Standard & Pro Caséta Bridges (`L-BDG2` & `L-BDGPRO2`):** Uses Lutron's local mutual-TLS **LEAP** protocol (`pylutron-caseta`), so standard non-Pro Caséta bridges get full local control without needing Telnet.
- **100% Local SmartThings Routines:** Edge LAN driver communicates directly with your Raspberry Pi bridge over your LAN.
- **Instant Push Updates + Zero UI Flicker:** Persistent LEAP socket receives immediate wall-switch changes, paired with delta-only capability event emission (`emit_delta`) and 6-second optimistic command holds.
- **Zero-Config UDP Discovery:** Automatically discovers the Pi bridge on UDP port `5065` (with a `bridgeIpOverride` preference fallback).
- **Resilient & Lightweight:** Non-blocking async command execution (`<15 ms` HTTP response), concurrency limits, and offline watchdog protection.

## Architecture
- **Python LEAP Bridge ([`bridge/bridge.py`](https://github.com/Wajo357/smartthings-lutron-bridge/blob/main/bridge/bridge.py)):** `systemd` service (`lutron-bridge.service`) exposing `/health`, `/api/devices`, and `/api/command` on HTTP `:5064` + UDP discovery beacon on `:5065`.
- **SmartThings Edge LAN Driver ([`edge-driver/src/init.lua`](https://github.com/Wajo357/smartthings-lutron-bridge/blob/main/edge-driver/src/init.lua)):** Auto-discovers the bridge and automatically creates child devices for your Lutron dimmers and switches.

## Setup Guide

### 1. Raspberry Pi Bridge Setup
1. Reserve a static DHCP IP for your Lutron Caséta Bridge in your router settings.
2. Clone this repository and run [`bridge/install.sh`](https://github.com/Wajo357/smartthings-lutron-bridge/blob/main/bridge/install.sh):
   ```bash
   git clone https://github.com/Wajo357/smartthings-lutron-bridge.git
   cd smartthings-lutron-bridge/bridge
   chmod +x install.sh
   ./install.sh
   ```
3. When prompted, enter your Lutron Bridge's LAN IP and press the small black pairing button on the back of your Lutron Bridge.
4. Verify the bridge is running:
   ```bash
   curl -s http://localhost:5064/health | python3 -m json.tool
   curl -s http://localhost:5064/api/devices | python3 -m json.tool
   ```

### 2. SmartThings Edge Driver Setup
1. Open the [Wajo357 Shared Edge Channel](https://smartthings.com/invite/WnllK5ZN382K/channels/9ad14999-5920-49e0-a3ee-38141d82f5d6) (`9ad14999-5920-49e0-a3ee-38141d82f5d6`), enroll your SmartThings Hub, and install **Lutron Caseta Local Bridge**.
2. Open the SmartThings mobile app and tap **+ → Add device → Scan for nearby devices**.
3. **Lutron Local Bridge** and all paired Caséta dimmers/switches will appear automatically.

## Sample Local SmartThings Routines
- **Motion-Activated Hallway/Stair Lighting:** *If* motion sensor detects motion between sunset and sunrise → *Then* set **Stairs Main Lights** to `40%` (runs 100% locally on your hub).
- **Goodnight All-Off:** *If* Goodnight virtual switch turns on → *Then* turn off all Lutron dimmers and switches instantaneously over LAN.

## Troubleshooting
- **Bridge not found during scan:** Open **Lutron Local Bridge → Settings (⋮)** in the SmartThings app and enter your Raspberry Pi's static IP in **Pi Bridge IP Override**.
- **Check Pi service logs:**
  ```bash
  sudo journalctl -u lutron-bridge.service -n 50 --no-pager
  ```

## License
Distributed under the [MIT License](https://github.com/Wajo357/smartthings-lutron-bridge/blob/main/LICENSE).
