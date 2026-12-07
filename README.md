# Spotify Soloist for Kodi (`service.soloist`)

A lightweight Kodi service add-on for **LibreELEC** that turns your Kodi device into a **Spotify Connect** receiver using Spotify's official [Soloist](https://developer.spotify.com/documentation/soloist) CLI.

## Features

* **Lossless PCM streaming:** Routes audio from Spotify Soloist through PulseAudio RTP multicast directly into Kodi's audio engine (`16-bit / 44.1 kHz` uncompressed PCM).
* **Live OSD metadata:** Displays track title, artist(s), album, and cover artwork in Kodi's On-Screen Display without interrupting playback between tracks.
* **Smart playback arbitration:** Automatically stops and hides the Spotify Connect receiver while Kodi is playing local media or movies, and restores availability once playback ends.
* **Automatic binary management:** Downloads and updates the official `soloist` binary for your device's architecture (`arm32`, `arm64`, `x86_64`) on first run.

---

## Installation & Configuration

### 1. Install the add-on
1. Download the repository zip file from the [GitHub Releases](https://github.com/KasparWinckler/kaster.repository/releases/latest) page.
2. In Kodi, go to **Settings** → **Add-ons** → **Install from zip file** and select the downloaded repository archive.
3. Select **Install from repository** → **Kaster Repository** → **Services** → **Soloist** and click **Install**.

### 2. Configure your Spotify Soloist API key
1. Obtain a developer API key from the [Spotify Soloist Dashboard](ttps://developer.spotify.com/dashboard/soloist) *(requires a Spotify Premium account)*.
2. Open **Settings** → **Add-ons** → **My add-ons** → **Services** → **Soloist** → **Configure**.
3. Select **Set Spotify Soloist API key**, paste your key, and confirm.
4. Once saved, the background service starts automatically and your Kodi device appears in the Spotify Connect device list.

### Optional settings
* **Device name:** Custom name shown in Spotify Connect (defaults to your system hostname).
* **Force binary update:** Deletes the cached Soloist binary and restarts the service to download it again.
* **Show Soloist binary info:** Displays the version and dynamic dependency information recorded at the last download.

---

## Technical Details

### Architecture Overview
1. **Systemd Service (`service.soloist.service`):** Launches `soloist.sh`, which verifies the API key, fetches the `soloist` binary if missing or outdated, configures PulseAudio, and starts the `soloist` daemon with a local WebSocket server (`--ws 127.0.0.1:0`).
2. **Audio Pipeline:** `soloist` outputs audio into a dedicated PulseAudio `module-null-sink` (`s16be`, 44.1 kHz, stereo), which `module-rtp-send` broadcasts over loopback multicast (`224.0.0.56`) alongside a runtime `/tmp/soloist.sdp` descriptor.
3. **Kodi Integration (`resources/lib/soloist.py`):** Connects to Soloist's local WebSocket API, opens `/tmp/soloist.sdp` in Kodi when Spotify playback starts, updates track metadata via `updateInfoTag()`, and stops the `systemd` unit whenever Kodi plays other media.

### Bundled `libatomic.so.1`
On certain architectures (such as 64-bit ARM), Spotify's prebuilt `soloist` binary links dynamically against `libatomic.so.1`, which is not included in LibreELEC's base image.

* This add-on bundles `libatomic.so.1` under `libs/<arch>/` and exports `LD_LIBRARY_PATH` at runtime.
* The bundled `libatomic.so.1` libraries are compiled directly from the official LibreELEC toolchain ([libatomic](https://github.com/KasparWinckler/LibreELEC.tv/tree/libatomic)).

### Preventing Log Floods with Multicast
When streaming RTP over unicast (`127.0.0.1`), closing or stopping playback in Kodi leaves no listener bound to the destination UDP port. As a result, the Linux kernel immediately replies to every PulseAudio RTP packet with an ICMP *Port Unreachable* error, flooding the system journal with socket errors dozens of times per second.

To eliminate these log floods without running dummy UDP drain sockets:
1. **Multicast destination (`224.0.0.56`):** Per RFC 1122, hosts never generate ICMP *Port Unreachable* responses for multicast packets, allowing PulseAudio to transmit silently when Kodi is not actively listening.
2. **Isolated loopback routing:** At service startup, `soloist.sh` enables multicast on `lo` (`ip link set lo multicast on`), disables strict reverse-path filtering on `lo` (`net.ipv4.conf.lo.rp_filter=0`), binds `module-rtp-send` to `source_ip=127.0.0.1` with `loop=1`, and routes `${RTP_ADDR}/32` strictly to `dev lo` so uncompressed PCM traffic never leaks onto your LAN or Wi-Fi.
3. **Clean teardown:** `ExecStopPost` invokes `soloist.sh stop_rtp` to unload the PulseAudio modules and remove `/tmp/soloist.sdp` and the temporary loopback route whenever the service stops.

---

## License

Licensed under the [GPL-3.0-or-later](LICENSE).
