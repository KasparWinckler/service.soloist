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
FILE_INFO="${DIR_BIN}/soloist.info"
FILE_SDP="/tmp/soloist.sdp"
FILE_MODULES="/tmp/service.soloist.pactl"
FILE_MULTICAST="/tmp/service.soloist.multicast"

stop_rtp() {
    rm -f "${FILE_SDP}"
    if [ -f "${FILE_MODULES}" ]; then
        for id in $(cat "${FILE_MODULES}"); do
            pactl unload-module "${id}" 2>/dev/null
        done
        rm -f "${FILE_MODULES}"
    fi
    if [ -f "${FILE_MULTICAST}" ]; then
        ip route del "$(cat "${FILE_MULTICAST}")/32" dev lo 2>/dev/null || true
        rm -f "${FILE_MULTICAST}"
    fi
}

start_rtp() {
    stop_rtp

    RTP_ADDR="${multicast_ip:-224.0.0.56}"
    RTP_PORT="${port:-34543}"
    SINK_NAME="${SERVICE}"

    ip link set lo multicast on 2>/dev/null || true
    sysctl -w net.ipv4.conf.lo.rp_filter=0 >/dev/null 2>&1 || true
    if ip route replace "${RTP_ADDR}/32" dev lo 2>/dev/null; then
        echo "${RTP_ADDR}" > "${FILE_MULTICAST}"
    fi

    id1=$(pactl load-module \
                module-null-sink \
                sink_name="${SINK_NAME}" \
                format=s16be \
                rate=44100 \
                channels=2 \
         ) || exit 1
    echo "${id1}" > "${FILE_MODULES}"

    id2=$(pactl load-module \
                module-rtp-send \
                source="${SINK_NAME}.monitor" \
                source_ip=127.0.0.1 \
                destination_ip="${RTP_ADDR}" \
                port="${RTP_PORT}" \
                loop=1 \
                inhibit_auto_suspend=always \
          ) || {
        stop_rtp
        exit 1
    }
    echo "${id2} ${id1}" > "${FILE_MODULES}"

    pactl suspend-sink "${SINK_NAME}" 0

    export PULSE_SINK="${SINK_NAME}"

    cat > "${FILE_SDP}" <<EOF
v=0
o=- 0 0 IN IP4 127.0.0.1
s=Soloist
c=IN IP4 ${RTP_ADDR}
t=0 0
m=audio ${RTP_PORT} RTP/AVP 10
a=rtpmap:10 L16/44100/2
EOF
}

get_soloist() {
    ARCH="$(uname -m)"
    export LD_LIBRARY_PATH="${LD_LIBRARY_PATH}:${ADDON_DIR}/libs/${ARCH}"

    if [ ! -x "${SOLOIST}" ]; then
        echo "soloist not found or not executable; downloading..."
    else
        "${SOLOIST}" --version >/dev/null 2>&1
        rc=$?

        if [ "${rc}" -eq 10 ]; then
            echo "soloist requires an update; downloading..."
        else
            return 0
        fi
    fi

    case "${ARCH}" in
        arm)
            arch="arm32"
            ;;
        aarch64)
            arch="arm64"
            ;;
        x86_64)
            arch="x86_64"
            ;;
        *)
            echo "Unsupported architecture: ${ARCH}"
            exit "${EXIT_NO_RESTART}"
            ;;
    esac

    url="https://soloist-builds.spotifycdn.com/soloist_release_${arch}.tar.gz"

    if ! curl -fsSL "${url}" | tar -xz -C "${DIR_BIN}"; then
        echo "Failed to download or extract soloist"
        exit 1
    fi

    if ! "${SOLOIST}" --version > "${FILE_INFO}.tmp"; then
        echo "Failed to inspect downloaded soloist binary"
        rm -f "${FILE_INFO}.tmp"
        exit 1
    fi
    LD_LIBRARY_PATH=/usr/lib ldd "${SOLOIST}" >> "${FILE_INFO}.tmp" 2>&1
    mv "${FILE_INFO}.tmp" "${FILE_INFO}"
}

case "${1:-}" in
    stop_rtp)
        stop_rtp
        exit 0
        ;;
    start|stop|restart)
        exec systemctl "$1" "${SERVICE}"
        ;;
    update)
        rm -f "${SOLOIST}" || exit 1
        exec systemctl restart "${SERVICE}"
        ;;
esac

get_soloist

case "${1:-}" in
    ctl)
        exec "${SOLOIST}" "${@}" --data-dir "${DIR_DATA}"
        ;;
    service)
        "$SOLOIST" --version

        if [ ! -f "${DIR_DATA}/credentials/api_key" ]; then
            echo "API key not found at ${DIR_DATA}/credentials/api_key; run setup-api-key first."
            exit "${EXIT_NO_RESTART}"
        fi

        start_rtp

        DEVICE_NAME="${device_name:-$(hostname)}"
        exec "${SOLOIST}" \
            --device-name "${DEVICE_NAME}" \
            --initial-volume 100 \
            --ws 127.0.0.1:0 \
            --data-dir "${DIR_DATA}" \
            --cache-dir "${DIR_CACHE}"
        ;;
    setup-api-key)
        "${SOLOIST}" "${@}" --data-dir "${DIR_DATA}"
        rc=$?
        if [ "${rc}" -ne 0 ]; then
            exit "${rc}"
        fi
        systemctl restart "${SERVICE}"
        exit $?
        ;;
    *)
        exec "${SOLOIST}" "${@}" --data-dir "${DIR_DATA}" --cache-dir "${DIR_CACHE}"
        ;;
esac
