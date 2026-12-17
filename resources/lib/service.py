# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Kaspar Winckler

import json
import os
import subprocess
import threading
import urllib.request
from enum import Enum, auto

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs
from PIL import Image
from websockets.sync.client import connect

ADDON = xbmcaddon.Addon()
ADDON_ID = ADDON.getAddonInfo("id")
ADDON_ICON = ADDON.getAddonInfo("icon")
ADDON_FANART = ADDON.getAddonInfo("fanart")
ADDON_DATA = xbmcvfs.translatePath(ADDON.getAddonInfo("profile"))

WS_ADDR_FILE = os.path.join(ADDON_DATA, "data", "ws.addr")
WS_PORT_FILE = os.path.join(ADDON_DATA, "data", "ws.port")
FANART_DIR = "/tmp/service.soloist.fanart"

DEFAULT_ART = {"thumb": ADDON_ICON, "icon": ADDON_ICON, "fanart": ADDON_FANART}
COVER_SIZES = ("xlarge", "large", "default", "small")


class State(Enum):
    IDLE = auto()
    STARTING = auto()
    PLAYING = auto()
    BLOCKED = auto()


def log(msg, level=xbmc.LOGINFO):
    xbmc.log(f"{ADDON_ID}: {msg}", level)


def read_config():
    return (
        ADDON.getSetting("device_name").strip(),
        ADDON.getSetting("rtp_addr").strip() or "224.0.0.56",
        ADDON.getSetting("rtp_port").strip() or "34543",
    )


def parse_item(item):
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
    art = {"thumb": thumb, "icon": thumb, "fanart": ""} if thumb else DEFAULT_ART

    return title, ", ".join(artists), album, art


def fanart_path(url):
    return os.path.join(FANART_DIR, f"{url.rsplit('/', 1)[-1]}.jpg")


def cleanup_fanart(keep=None):
    try:
        keep_set = set(keep) if keep else set()
        for name in os.listdir(FANART_DIR):
            path = os.path.join(FANART_DIR, name)
            if path not in keep_set:
                try:
                    os.remove(path)
                except OSError:
                    pass
        if not keep_set:
            os.rmdir(FANART_DIR)
    except OSError:
        pass


class SoloistPlayer(xbmc.Player):
    """Bridges Spotify Soloist (WebSocket + PulseAudio RTP) and Kodi's player.

    Kodi playback ownership state machine:

               WS: active & playing
               [unsuspend + play()]
        ┌──────────────────────────────┐
        │                              ▼
    ┌───────┐  WS: !active [stop()]  ┌──────────┐
    │ IDLE  │◄───────────────────────┤ STARTING │
    └───┬───┘                        └────┬─────┘
      ▲ │                                 │ onAVStarted (soloist)
      │ │                                 ▼
      │ │  onAVStarted (local)       ┌─────────┐
      │ │  [systemctl stop]          │ PLAYING │
      │ ├───────────────────────────►└────┬────┘
      │ │                                 │
      │ │  onAVStarted (local)            │ WS: !active [stop()]
      │ │  [systemctl stop]               │ user stop [deactivate]
      │ ▼                                 ▼
    ┌─────────┐  playback finished   ┌─────────┐
    │ BLOCKED ├─────────────────────►│  IDLE   │
    └─────────┘  [systemctl start]   └─────────┘
    """

    def __init__(self, monitor):
        super().__init__()
        self.monitor = monitor
        self.ws = None
        self.is_active = False
        self.is_playing = False
        self.track_uri = None
        self.pending_metadata = None
        self.rtp_url = self.read_rtp_url()

        was_soloist = self.is_soloist()
        self.state = (
            State.BLOCKED if (self.isPlaying() and not was_soloist) else State.IDLE
        )

        self.item = xbmcgui.ListItem(offscreen=True)
        self.item.setMimeType("application/sdp")
        self.item.setProperty("inputstream", "inputstream.ffmpeg")
        self.item.setProperty("isrealtimestream", "true")
        self.item.setLabel("Spotify Connect")
        self.item.setArt(DEFAULT_ART)
        self.tag = self.item.getMusicInfoTag()

        self.lock = threading.Lock()
        self.sync_needed = threading.Event()
        self.metadata_needed = threading.Event()

        self.systemctl_cond = threading.Condition()
        self.systemctl_action = None
        self.systemctl_closing = False
        self.systemctl_thread = threading.Thread(
            target=self.systemctl_worker, daemon=True
        )
        self.systemctl_thread.start()

        self.fanart_cond = threading.Condition()
        self.fanart_job = None
        self.fanart_prefetch = None
        self.fanart_closing = False
        self.fanart_thread = threading.Thread(target=self.fanart_worker, daemon=True)
        self.fanart_thread.start()

        if was_soloist:
            self.stop()
        if self.state is State.BLOCKED:
            self.systemctl("stop")

    @staticmethod
    def read_rtp_url(config=None):
        _, addr, port = config or read_config()
        return f"rtp://{addr}:{port}"

    @staticmethod
    def unsuspend_sink():
        subprocess.run(
            ["pactl", "suspend-sink", ADDON_ID, "0"],
            capture_output=True,
            check=False,
        )

    def systemctl_worker(self):
        while True:
            with self.systemctl_cond:
                while self.systemctl_action is None and not self.systemctl_closing:
                    self.systemctl_cond.wait()
                if self.systemctl_closing:
                    return
                action = self.systemctl_action
                self.systemctl_action = None

            log(f"systemctl {action} {ADDON_ID}")
            res = subprocess.run(
                ["systemctl", action, ADDON_ID],
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode != 0:
                err = (res.stderr or res.stdout or "").strip()
                log(f"{action} failed (rc={res.returncode}): {err}", xbmc.LOGERROR)

    def systemctl(self, action):
        with self.systemctl_cond:
            if not self.systemctl_closing:
                self.systemctl_action = action
                self.systemctl_cond.notify()

    def fanart_worker(self):
        while True:
            with self.fanart_cond:
                while (
                    self.fanart_job is None
                    and self.fanart_prefetch is None
                    and not self.fanart_closing
                ):
                    self.fanart_cond.wait()
                if self.fanart_closing:
                    return
                if self.fanart_job is not None:
                    uri, meta = self.fanart_job
                    self.fanart_job = None
                    url = meta[3]["thumb"]
                else:
                    uri, meta = None, None
                    url = self.fanart_prefetch
                    self.fanart_prefetch = None

            target = fanart_path(url)
            try:
                if not os.path.exists(target):
                    os.makedirs(FANART_DIR, exist_ok=True)
                    with (
                        urllib.request.urlopen(url, timeout=3.0) as resp,
                        Image.open(resp) as img,
                    ):
                        img = img.convert("RGB")
                        w, h = img.size
                        new_w = max(w, int(h * 16 / 9))
                        canvas = Image.new("RGB", (new_w, h), (0, 0, 0))
                        canvas.paste(img, ((new_w - w) // 2, 0))
                        tmp = f"{target}.tmp"
                        canvas.save(tmp, "JPEG", optimize=True)
                        os.replace(tmp, target)
                    keep = [target, self.item.getArt("fanart")]
                    with self.fanart_cond:
                        if self.fanart_prefetch:
                            keep.append(fanart_path(self.fanart_prefetch))
                    cleanup_fanart(keep=keep)
            except Exception as e:
                log(f"Failed to build fanart: {e}", xbmc.LOGDEBUG)
                continue

            if uri is not None:
                with self.lock:
                    if self.track_uri == uri and not self.pending_metadata:
                        title, artist, album, art = meta
                        self.pending_metadata = (
                            title,
                            artist,
                            album,
                            {**art, "fanart": target},
                        )
                        self.request_sync("metadata")

    def request_fanart(self, uri, meta):
        with self.fanart_cond:
            if not self.fanart_closing:
                self.fanart_job = (uri, meta)
                self.fanart_cond.notify()

    def prefetch_fanart(self, url):
        if os.path.exists(fanart_path(url)):
            return
        with self.fanart_cond:
            if not self.fanart_closing:
                self.fanart_prefetch = url
                self.fanart_cond.notify()

    def close(self):
        with self.lock:
            ws = self.ws
        if ws:
            try:
                ws.close()
            except Exception:
                pass
        with self.systemctl_cond:
            self.systemctl_closing = True
            self.systemctl_cond.notify()
        with self.fanart_cond:
            self.fanart_closing = True
            self.fanart_cond.notify()
        self.systemctl_thread.join(timeout=2.0)
        self.fanart_thread.join(timeout=2.0)
        cleanup_fanart()

    def request_sync(self, cmd="sync"):
        if cmd == "metadata":
            self.metadata_needed.set()
        else:
            self.sync_needed.set()

    def send_command(self, command, **kwargs):
        with self.lock:
            ws = self.ws
        if not ws:
            return
        try:
            ws.send(json.dumps({"type": "command", "command": command, **kwargs}))
        except Exception as e:
            log(f"Command '{command}' failed: {e}", xbmc.LOGDEBUG)

    def is_soloist(self):
        try:
            return self.isPlaying() and self.getPlayingFile().rstrip(
                "/"
            ) == self.rtp_url.rstrip("/")
        except Exception:
            return False

    def update_metadata(self, item):
        uri = item.get("uri") if item else None
        with self.lock:
            if uri == self.track_uri:
                return
            self.track_uri = uri
            self.pending_metadata = parse_item(item)

        self.request_sync("metadata")

    def apply_metadata(self):
        if self.monitor.abortRequested():
            return
        with self.lock:
            uri = self.track_uri
            meta = self.pending_metadata
            self.pending_metadata = None
        if not meta:
            return

        title, artist, album, art = meta
        if art is not DEFAULT_ART and art["thumb"] and not art["fanart"]:
            target = fanart_path(art["thumb"])
            if os.path.exists(target):
                art = {**art, "fanart": target}
            else:
                art = {**art, "fanart": self.item.getArt("fanart")}
                self.request_fanart(uri, meta)

        self.item.setLabel(title)
        self.item.setArt(art)
        self.tag.setTitle(title)
        self.tag.setArtist(artist)
        self.tag.setAlbum(album)

        if self.is_soloist():
            self.updateInfoTag(self.item)

    def sync(self):
        if self.monitor.abortRequested():
            return

        action = None
        rtp_url = None
        wake_sink = False

        with self.lock:
            if not self.is_active:
                if self.state in (State.STARTING, State.PLAYING) or self.is_soloist():
                    self.state = State.IDLE
                    action = "stop"
            elif (
                self.state is State.IDLE
                and not self.isPlaying()
                and self.ws is not None
            ):
                wake_sink = True
                if self.is_playing:
                    self.state = State.STARTING
                    rtp_url = self.rtp_url
                    self.item.setPath(rtp_url)
                    action = "play"

        if self.monitor.abortRequested():
            return

        if wake_sink:
            self.unsuspend_sink()

        if action == "stop":
            log("Stopping Soloist stream")
            self.stop()
        elif action == "play":
            log(f"Starting Soloist stream ({rtp_url})")
            self.play(rtp_url, self.item)

    def onAVStarted(self):
        with self.lock:
            if self.is_soloist():
                self.state = State.PLAYING
                return

            self.is_active = False
            self.is_playing = False
            if self.state is not State.BLOCKED:
                self.state = State.BLOCKED
                self.systemctl("stop")

    def on_playback_finish(self, user_stopped=False):
        try:
            if self.isPlaying() and self.getPlayingFile().rstrip("/") not in (
                "",
                self.rtp_url.rstrip("/"),
            ):
                return
        except Exception:
            pass

        should_deactivate = False
        should_start = False

        with self.lock:
            prev_state = self.state
            self.state = State.IDLE

            if (
                user_stopped
                and prev_state in (State.STARTING, State.PLAYING)
                and self.is_active
            ):
                self.is_active = False
                self.is_playing = False
                should_deactivate = True
            elif prev_state is State.BLOCKED:
                should_start = True

        if should_deactivate:
            log("Playback stopped in Kodi; deactivating Soloist")
            self.send_command("deactivate")
        elif should_start:
            self.systemctl("start")

    def onPlayBackStopped(self):
        self.on_playback_finish(user_stopped=True)

    def onPlayBackEnded(self):
        self.on_playback_finish(user_stopped=False)

    def onPlayBackError(self):
        self.on_playback_finish(user_stopped=False)


class SoloistMonitor(xbmc.Monitor):
    def __init__(self):
        super().__init__()
        self.player = None
        self.config = read_config()

    def onSettingsChanged(self):
        if not self.player:
            return
        new_config = read_config()
        if new_config == self.config:
            return
        self.config = new_config

        with self.player.lock:
            self.player.rtp_url = self.player.read_rtp_url(new_config)
            if (
                self.player.state in (State.STARTING, State.PLAYING)
                or self.player.is_soloist()
            ):
                self.player.is_active = False
                self.player.is_playing = False
                self.player.state = State.IDLE
                self.player.request_sync()
            if self.player.state is not State.BLOCKED:
                self.player.systemctl("restart")


def read_ws_url():
    try:
        with open(WS_ADDR_FILE, encoding="utf-8") as f:
            addr = f.read().strip()
        with open(WS_PORT_FILE, encoding="utf-8") as f:
            port = int(f.read().strip())
        return f"ws://{addr}:{port}" if addr and port > 0 else None
    except Exception:
        return None


def handle_event(player, event):
    match event:
        case {"type": "auth_state" | "device_changed", "is_active": is_active}:
            new_active = bool(is_active)
            with player.lock:
                changed = new_active != player.is_active
                player.is_active = new_active
            if changed or event["type"] == "auth_state":
                player.request_sync()
        case {"type": "playback_state", "is_active": is_active, "status": status}:
            new_active = bool(is_active)
            with player.lock:
                changed = new_active != player.is_active
                player.is_active = new_active
                if status != "buffering":
                    new_playing = status == "playing"
                    changed = changed or (new_playing != player.is_playing)
                    player.is_playing = new_playing
            player.update_metadata(event.get("item"))
            if changed:
                player.request_sync()
        case {"type": "playback_changed", "status": status} if status != "buffering":
            new_playing = status == "playing"
            with player.lock:
                changed = new_playing != player.is_playing
                player.is_playing = new_playing
            if changed:
                player.request_sync()
        case {"type": "track_changed", "item": item}:
            player.update_metadata(item)
        case {"type": "queue_changed", "upcoming": [next_entry, *_]}:
            next_item = next_entry.get("item") if isinstance(next_entry, dict) else None
            if next_item:
                _, _, _, next_art = parse_item(next_item)
                if next_art is not DEFAULT_ART and next_art["thumb"]:
                    player.prefetch_fanart(next_art["thumb"])


def run_observer(monitor, player):
    while not monitor.abortRequested():
        ws_url = read_ws_url()
        if not ws_url:
            if monitor.waitForAbort(1.0):
                break
            continue

        try:
            with connect(ws_url, open_timeout=1.0, close_timeout=1.0) as ws:
                with player.lock:
                    player.ws = ws
                log(f"Connected to {ws_url}")
                for raw in ws:
                    if monitor.abortRequested():
                        break
                    handle_event(player, json.loads(raw))
        except Exception as e:
            log(f"WebSocket disconnected: {e}", xbmc.LOGDEBUG)
        finally:
            with player.lock:
                player.ws = None
                player.is_active = False
                player.is_playing = False
                player.track_uri = None
            if not monitor.abortRequested():
                player.request_sync()

        if monitor.waitForAbort(2.0):
            break


def run():
    monitor = SoloistMonitor()
    player = SoloistPlayer(monitor)
    monitor.player = player

    observer = threading.Thread(
        target=run_observer, args=(monitor, player), daemon=True
    )
    observer.start()

    while not monitor.abortRequested():
        if player.metadata_needed.is_set():
            player.metadata_needed.clear()
            player.apply_metadata()
        if player.sync_needed.is_set():
            player.sync_needed.clear()
            player.sync()

        if monitor.waitForAbort(0.1):
            break

    player.close()
    observer.join(timeout=2.0)
