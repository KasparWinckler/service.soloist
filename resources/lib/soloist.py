# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Kaspar Winckler

import json
import os
import subprocess
import sys
import threading
import time

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs
from websockets.sync.client import connect

ADDON = xbmcaddon.Addon()
ADDON_ID = ADDON.getAddonInfo("id")
ADDON_NAME = ADDON.getAddonInfo("name")
ADDON_ICON = ADDON.getAddonInfo("icon")
ADDON_FANART = ADDON.getAddonInfo("fanart")
ADDON_PATH = ADDON.getAddonInfo("path")
ADDON_DATA = xbmcvfs.translatePath(ADDON.getAddonInfo("profile"))
SOLOIST_SCRIPT = os.path.join(ADDON_PATH, "bin", "soloist.sh")

SDP_FILE = "/tmp/soloist.sdp"
WS_ADDR_FILE = os.path.join(ADDON_DATA, "data", "ws.addr")
WS_PORT_FILE = os.path.join(ADDON_DATA, "data", "ws.port")

DEFAULT_ART = {"thumb": ADDON_ICON, "icon": ADDON_ICON, "fanart": ADDON_FANART}
COVER_SIZES = ("xlarge", "large", "default", "small")


def log(msg, level=xbmc.LOGINFO):
    xbmc.log(f"{ADDON_ID}: {msg}", level)


def systemctl(action):
    log(f"{action.capitalize()}ing {ADDON_ID}.service")
    subprocess.run(["/bin/sh", SOLOIST_SCRIPT, action], check=False)


def setup_api_key():
    addon = xbmcaddon.Addon()
    dialog = xbmcgui.Dialog()
    api_key = dialog.input(addon.getLocalizedString(32010)).strip()
    if not api_key:
        return

    res = subprocess.run(
        ["/bin/sh", SOLOIST_SCRIPT, "setup-api-key"],
        input=f"{api_key}\n",
        capture_output=True,
        text=True,
        check=False,
    )

    if res.returncode == 0:
        dialog.notification(ADDON_NAME, addon.getLocalizedString(32012))
    else:
        err = (res.stderr or res.stdout or "").strip()
        log(f"setup-api-key failed (rc={res.returncode}): {err}", xbmc.LOGERROR)
        dialog.notification(
            ADDON_NAME, addon.getLocalizedString(32013), xbmcgui.NOTIFICATION_ERROR
        )


def force_update():
    addon = xbmcaddon.Addon()
    dialog = xbmcgui.Dialog()
    res = subprocess.run(
        ["/bin/sh", SOLOIST_SCRIPT, "update"],
        capture_output=True,
        text=True,
        check=False,
    )

    if res.returncode == 0:
        dialog.notification(ADDON_NAME, addon.getLocalizedString(32053))
    else:
        err = (res.stderr or res.stdout or "").strip()
        log(f"Soloist binary update failed (rc={res.returncode}): {err}", xbmc.LOGERROR)
        dialog.notification(
            ADDON_NAME, addon.getLocalizedString(32054), xbmcgui.NOTIFICATION_ERROR
        )


def show_info():
    dialog = xbmcgui.Dialog()
    info_path = os.path.join(ADDON_DATA, "bin", "soloist.info")
    try:
        with open(info_path, encoding="utf-8") as info_file:
            info = info_file.read()
    except OSError:
        dialog.ok(ADDON_NAME, xbmcaddon.Addon().getLocalizedString(32052))
        return

    dialog.textviewer(xbmcaddon.Addon().getLocalizedString(32050), info, usemono=True)


def _parse_item(item):
    if not item:
        return "Spotify Connect", "", "", DEFAULT_ART

    dec = item.get("decorations") or {}
    title = (dec.get("identity") or {}).get("name") or "Spotify Connect"

    artists = []
    for creator in dec.get("creators") or []:
        entity = creator.get("entity") or {}
        name = ((entity.get("decorations") or {}).get("identity") or {}).get("name")
        if name:
            artists.append(name)

    parent = (dec.get("parent") or {}).get("entity") or {}
    album = ((parent.get("decorations") or {}).get("identity") or {}).get("name") or ""

    covers = {
        c["size"]: c["url"]
        for c in (dec.get("visual_identity") or {}).get("cover") or []
        if c.get("size") and c.get("url")
    }
    thumb = next((covers[size] for size in COVER_SIZES if size in covers), "")
    art = {"thumb": thumb, "icon": thumb, "fanart": thumb} if thumb else DEFAULT_ART

    return title, ", ".join(artists), album, art


class SoloistPlayer(xbmc.Player):
    def __init__(self):
        super().__init__()
        self.ws = None
        self.is_active = False
        self.status = "idle"
        self.service_paused = False
        self.was_soloist = False

        self._lock = threading.Lock()
        self._last_play_ts = 0.0
        self._track_uri = None

        self._item = xbmcgui.ListItem(path=SDP_FILE, offscreen=True)
        self._item.setLabel("Spotify Connect")
        self._item.setArt(DEFAULT_ART)
        self._tag = self._item.getMusicInfoTag()

    def send_command(self, command, **kwargs):
        with self._lock:
            ws = self.ws
        if not ws:
            return
        try:
            ws.send(json.dumps({"type": "command", "command": command, **kwargs}))
        except Exception as e:
            log(f"Command '{command}' failed: {e}", xbmc.LOGDEBUG)

    def is_soloist(self):
        try:
            return self.isPlaying() and self.getPlayingFile() == SDP_FILE
        except Exception:
            return False

    def update_metadata(self, item):
        uri = item.get("uri") if item else None
        if uri == self._track_uri:
            return
        self._track_uri = uri

        title, artist, album, art = _parse_item(item)
        self._item.setLabel(title)
        self._item.setArt(art)
        self._tag.setTitle(title)
        self._tag.setArtist(artist)
        self._tag.setAlbum(album)

        if self.is_soloist():
            self.updateInfoTag(self._item)

    def sync(self):
        if not self.is_active:
            if self.was_soloist or self.is_soloist():
                self.was_soloist = False
                self._last_play_ts = 0.0
                log("Stopping Soloist stream")
                self.stop()
            return

        if self.isPlaying() and not self.is_soloist():
            return

        now = time.time()
        if (
            self.status == "playing"
            and not self.is_soloist()
            and os.path.exists(SDP_FILE)
            and (now - self._last_play_ts) > 2.0
        ):
            self._last_play_ts = now
            log("Starting Soloist stream")
            self.play(SDP_FILE, self._item)

    def onAVStarted(self):
        self._last_play_ts = 0.0
        if self.is_soloist():
            self.was_soloist = True
            return

        self.was_soloist = False
        self.is_active = False
        self.status = "idle"
        if not self.service_paused:
            self.service_paused = True
            systemctl("stop")

    def _on_playback_finish(self, user_stopped=False):
        was_soloist = self.was_soloist
        self.was_soloist = False
        self._last_play_ts = 0.0

        if user_stopped and was_soloist and self.is_active:
            self.is_active = False
            self.status = "idle"
            log("Playback stopped in Kodi; deactivating Soloist")
            self.send_command("deactivate")
        elif self.service_paused:
            self.service_paused = False
            systemctl("start")

    def onPlayBackStopped(self):
        self._on_playback_finish(user_stopped=True)

    def onPlayBackEnded(self):
        self._on_playback_finish(user_stopped=False)

    def onPlayBackError(self):
        self._on_playback_finish(user_stopped=False)


class SoloistMonitor(xbmc.Monitor):
    def __init__(self, player):
        super().__init__()
        self.player = player

    def onSettingsChanged(self):
        if self.player.was_soloist or self.player.is_soloist():
            self.player.was_soloist = False
            self.player.stop()
        self.player.service_paused = False
        systemctl("restart")


def _read_ws_url():
    try:
        with open(WS_ADDR_FILE, encoding="utf-8") as f:
            addr = f.read().strip()
        with open(WS_PORT_FILE, encoding="utf-8") as f:
            port = int(f.read().strip())
        return f"ws://{addr}:{port}" if addr and port > 0 else None
    except Exception:
        return None


def _handle_event(player, event):
    match event:
        case {"type": "auth_state" | "device_changed", "is_active": is_active}:
            player.is_active = bool(is_active)
            player.sync()
        case {"type": "playback_state", "is_active": is_active, "status": status}:
            player.is_active = bool(is_active)
            if status != "buffering":
                player.status = status
            player.update_metadata(event.get("item"))
            player.sync()
        case {"type": "playback_changed", "status": status} if status != "buffering":
            player.status = status
            player.sync()
        case {"type": "track_changed", "item": item}:
            player.update_metadata(item)


def run_observer(monitor, player):
    while not monitor.abortRequested():
        ws_url = _read_ws_url()
        if not ws_url:
            if monitor.waitForAbort(1.0):
                break
            continue

        try:
            with connect(ws_url) as ws:
                with player._lock:
                    player.ws = ws
                log(f"Connected to {ws_url}")
                for raw in ws:
                    if monitor.abortRequested():
                        break
                    _handle_event(player, json.loads(raw))
        except Exception as e:
            log(f"WebSocket disconnected: {e}", xbmc.LOGDEBUG)
        finally:
            with player._lock:
                player.ws = None

        if monitor.waitForAbort(2.0):
            break


def service():
    player = SoloistPlayer()
    monitor = SoloistMonitor(player)
    threading.Thread(target=run_observer, args=(monitor, player), daemon=True).start()
    monitor.waitForAbort()


def script():
    if len(sys.argv) < 2:
        xbmcaddon.Addon().openSettings()
        return

    match sys.argv[1]:
        case "force-update":
            force_update()
        case "setup-api-key":
            setup_api_key()
        case "show-info":
            show_info()
        case _:
            log(f"Unknown script command: {sys.argv[1]!r}", xbmc.LOGWARNING)
