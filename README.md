# Spotify Soloist for Kodi (`service.soloist`)

Turn your **LibreELEC** Kodi box into a seamless **Spotify Connect** speaker. Just open Spotify on your phone or computer, pick your Kodi device, and press play—no switching inputs, no extra apps, and no fuss.

## Why It Just Works

* **Instant Spotify Connect:** Select your Kodi box right from the Spotify app and music starts playing through your TV or speakers at the audio quality configured in your Spotify app.
* **Full TV Display:** Shows the song title, artist, album, square cover art, and a full-screen 16:9 widescreen background on your Kodi screen.
* **Plays Nice with Movies & TV:** Start a movie or show in Kodi and Spotify automatically steps aside—once you're done watching, it's ready for music again.
* **Works with Your Remote:** Pressing Stop on your Kodi remote cleanly stops Spotify too.
* **Easy Maintenance:** Automatically downloads Spotify's official [Soloist](https://developer.spotify.com/documentation/soloist) player for your device (`arm32`, `arm64`, or `x86_64`), with one-click updates in the add-on settings whenever a 90-day build expires.

---

## Setup (2 Minutes)

### 1. Install the Add-on
1. Download the Kaster repository zip file from [GitHub](https://github.com/KasparWinckler/kaster.repository/releases/latest).
2. In Kodi, go to **Settings** → **Add-ons** → **Install from zip file** and pick the downloaded zip file.
3. Go to **Install from repository** → **Kaster Repository** → **Services** → **Soloist** and click **Install**.

### 2. Add Your Spotify Soloist API Key
*(Requires a Spotify Premium account)*

1. Go to the [Spotify Soloist Dashboard](https://developer.spotify.com/dashboard/soloist) and generate a free API key.
2. Open the **Soloist** music add-on (or go to **Settings** → **Add-ons** → **My add-ons** → **Services** → **Soloist** → **Configure**).
3. Select **Set Spotify Soloist API key**, paste your key, and click **OK**.
4. Your Kodi device now appears in the Spotify app ready to play!

---

## Optional Settings

* **Device name:** Change the name shown in your Spotify app (defaults to your LibreELEC hostname).
* **RTP address & port:** Customize the local multicast address and port (defaults to `224.0.0.56:34543`).
* **Update / Info / Reset:** Update the Soloist binary, check build and library diagnostics, or reset your API key, cache, and data right from the add-on settings.

---

## Under the Hood (For Tinkerers)

* **Audio routing:** Streams uncompressed 16-bit / 44.1 kHz PCM from `soloist` via a local PulseAudio null sink and isolated loopback RTP multicast (`224.0.0.56:34543`) directly into Kodi's native audio player (`PAPlayer`)—avoiding ICMP port-unreachable log floods without leaking multicast traffic onto your home network.
* **Metadata & fanart:** Subscribes to `soloist`'s local WebSocket API for real-time track updates and pre-renders letterboxed 16:9 fanart in `/tmp` so cover transitions never crop or flash.
* **Architecture support:** Bundles `libatomic.so.1` compiled from the official [LibreELEC toolchain](https://github.com/KasparWinckler/LibreELEC.tv/tree/libatomic) so all architectures (such as Raspberry Pi) work out of the box.

## License

Licensed under the [GPL-3.0-or-later](LICENSE). Spotify and Spotify Soloist are trademarks of Spotify AB; see the [Spotify Soloist documentation](https://developer.spotify.com/documentation/soloist) for terms and third-party notices.
