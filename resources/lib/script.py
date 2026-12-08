# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Kaspar Winckler

import os
import subprocess
import sys

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

ADDON = xbmcaddon.Addon()
ADDON_ID = ADDON.getAddonInfo("id")
ADDON_NAME = ADDON.getAddonInfo("name")
ADDON_PATH = xbmcvfs.translatePath(ADDON.getAddonInfo("path"))
SCRIPT_SH = os.path.join(ADDON_PATH, "bin", "soloist.sh")
STRING = ADDON.getLocalizedString


def log(msg, level=xbmc.LOGINFO):
    xbmc.log(f"{ADDON_ID}: {msg}", level)


def run_sh(*args, input_data=None, title=None):
    cmd = ["/bin/sh", SCRIPT_SH, *args]
    bg = None
    if title:
        bg = xbmcgui.DialogProgressBG()
        bg.create(ADDON_NAME, title)
    try:
        return subprocess.run(
            cmd,
            input=input_data,
            capture_output=True,
            text=True,
            check=False,
        )
    finally:
        if bg:
            bg.close()


def notify(msg, title=ADDON_NAME, icon=xbmcgui.NOTIFICATION_INFO):
    xbmcgui.Dialog().notification(title, msg, icon, 3000)


def run_action(action, label_id, input_data=None, confirm=False, progress=False):
    title = STRING(label_id)
    if confirm and not xbmcgui.Dialog().yesno(title, STRING(32040)):
        return

    res = run_sh(action, input_data=input_data, title=title if progress else None)
    if res.returncode == 0:
        notify(STRING(32041), title=title)
    else:
        err = (res.stderr or res.stdout or "").strip() or STRING(32042)
        log(f"{action} failed (rc={res.returncode}): {err}", xbmc.LOGERROR)
        xbmcgui.Dialog().ok(title, err)


def handle_setup_api_key():
    key = xbmcgui.Dialog().input(STRING(32011), type=xbmcgui.INPUT_ALPHANUM)
    if key and key.strip():
        run_action("setup-api-key", 32011, input_data=f"{key.strip()}\n")


def handle_info():
    title = STRING(32021)
    res = run_sh("info", title=title)
    output = (res.stdout or res.stderr or "").strip() or STRING(32043)
    xbmcgui.Dialog().textviewer(title, output, usemono=True)


def run():
    if len(sys.argv) < 2 or not sys.argv[1]:
        ADDON.openSettings()
        return

    flag = sys.argv[1]

    if flag == "setup-api-key":
        handle_setup_api_key()
    elif flag == "info":
        handle_info()
    elif flag == "update":
        run_action("update", 32023, progress=True)
    elif flag == "reset_api_key":
        run_action("reset_api_key", 32013, confirm=True)
    elif flag == "reset_cache":
        run_action("reset_cache", 32031, confirm=True)
    elif flag == "reset_data":
        run_action("reset_data", 32033, confirm=True)
    else:
        log(f"Unknown flag: '{flag}'", xbmc.LOGINFO)
