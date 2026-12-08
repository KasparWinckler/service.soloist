#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Kaspar Winckler

SERVICE="service.soloist"

. /etc/profile
oe_setup_addon "${SERVICE}"

EXIT_NO_RESTART=2

DIR_BIN="${ADDON_HOME}/bin"
DIR_CACHE="${ADDON_HOME}/cache"
DIR_DATA="${ADDON_HOME}/data"
mkdir -p "${DIR_BIN}" "${DIR_CACHE}" "${DIR_DATA}" || exit "${EXIT_NO_RESTART}"

SOLOIST="${DIR_BIN}/soloist"
FILE_MULTICAST="/tmp/service.soloist.multicast"

ARCH="$(uname -m)"
export LD_LIBRARY_PATH="${LD_LIBRARY_PATH}:${ADDON_DIR}/libs/${ARCH}"

reset_path() {
    [ -n "$1" ] || exit 1
    systemctl is-active --quiet "${SERVICE}"
    rc=$?
    systemctl stop "${SERVICE}" || exit 1
    rm -rf "$1" || exit 1
    if [ "$1" = "${SOLOIST}" ]; then
        soloist_install
    fi
    [ "${rc}" -eq 0 ] && exec systemctl start "${SERVICE}"
    exit 0
}

stop_rtp() {
    pactl list modules short 2>/dev/null | grep -F "${SERVICE}" | while read -r id _; do
        pactl unload-module "${id}" 2>/dev/null
    done
    if [ -f "${FILE_MULTICAST}" ]; then
        ip route del "$(cat "${FILE_MULTICAST}")/32" dev lo 2>/dev/null || true
        rm -f "${FILE_MULTICAST}"
    fi
}

start_rtp() {
    stop_rtp

    rtp_addr="${rtp_addr:-224.0.0.56}"
    rtp_port="${rtp_port:-34543}"
    sink_name="${SERVICE}"

    ip link set lo multicast on 2>/dev/null || true
    sysctl -w net.ipv4.conf.lo.rp_filter=0 >/dev/null 2>&1 || true
    if ip route replace "${rtp_addr}/32" dev lo 2>/dev/null; then
        echo "${rtp_addr}" > "${FILE_MULTICAST}"
    fi

    (
        set -e

        pactl load-module module-null-sink \
            sink_name="${sink_name}" format=s16be rate=44100 channels=2 >/dev/null

        pactl load-module module-rtp-send \
            source="${sink_name}.monitor" source_ip=127.0.0.1 \
            destination_ip="${rtp_addr}" port="${rtp_port}" \
            loop=1 inhibit_auto_suspend=always >/dev/null
    ) || exit 1

    export PULSE_SINK="${sink_name}"
}

soloist_info() {
    if [ ! -x "${SOLOIST}" ]; then
        echo "soloist is not installed at ${SOLOIST}"
        return 0
    fi

    "${SOLOIST}" --version 2>&1 || true
    echo ""
    LD_LIBRARY_PATH=/usr/lib ldd "${SOLOIST}" 2>&1 || true
}

soloist_install() {
    if [ -x "${SOLOIST}" ]; then
        return 0
    fi

    echo "soloist not found or not executable; downloading..."

    case "${ARCH}" in
        aarch64) arch="arm64" ;;
        arm)     arch="arm32" ;;
        x86_64)  arch="x86_64" ;;
        *)
            echo "Unsupported architecture: ${ARCH}"
            exit "${EXIT_NO_RESTART}"
            ;;
    esac

    url="https://soloist-builds.spotifycdn.com/soloist_release_${arch}.tar.gz"
    file_tar="${DIR_BIN}/soloist.tar.gz.tmp"

    (
        set -e

        curl -fsSL "${url}" -o "${file_tar}"
        tar -xzf "${file_tar}" -C "${DIR_BIN}"
        rm -f "${file_tar}"
        chmod +x "${SOLOIST}"
    ) || {
        echo "Failed to install soloist"
        rm -f "${file_tar}" "${SOLOIST}"
        exit 1
    }
}

soloist_service() {
    "${SOLOIST}" --version || exit 1

    if [ ! -f "${DIR_DATA}/credentials/api_key" ]; then
        echo "API key not found at ${DIR_DATA}/credentials/api_key; run setup-api-key first."
        exit "${EXIT_NO_RESTART}"
    fi

    start_rtp

    device_name="${device_name:-$(hostname)}"
    "${SOLOIST}" \
        --device-name "${device_name}" \
        --initial-volume 100 \
        --ws 127.0.0.1:0 \
        --data-dir "${DIR_DATA}" \
        --cache-dir "${DIR_CACHE}" &
    pid=$!
    trap 'kill -TERM "${pid}" 2>/dev/null' TERM INT
    wait "${pid}"
    rc=$?

    if [ "${rc}" -eq 10 ]; then
        echo "soloist is outdated; removing binary..."
        rm -f "${SOLOIST}"
    fi
    exit "${rc}"
}

command="${1:-}"

case "${command}" in
    reset_api_key)
        reset_path "${DIR_DATA}/credentials/api_key"
        ;;
    reset_cache)
        reset_path "${DIR_CACHE}"
        ;;
    reset_data)
        reset_path "${DIR_DATA}"
        ;;
    update)
        reset_path "${SOLOIST}"
        ;;
    info)
        soloist_info
        exit 0
        ;;
    stop_rtp)
        stop_rtp
        exit 0
        ;;
esac

soloist_install

case "${command}" in
    ctl)
        exec "${SOLOIST}" "${@}" --data-dir "${DIR_DATA}"
        ;;
    service)
        soloist_service
        ;;
    setup-api-key)
        "${SOLOIST}" "${@}" --data-dir "${DIR_DATA}" &&
        exec systemctl restart "${SERVICE}"
        exit 1
        ;;
    *)
        exec "${SOLOIST}" "${@}" --data-dir "${DIR_DATA}" --cache-dir "${DIR_CACHE}"
        ;;
esac
