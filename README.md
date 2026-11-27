# Ondina

Stream what your Windows PC is playing to an AirPlay speaker (HomePod, HomePod mini,
Sonos and other AirPlay receivers), live, with volume control.

Ondina is an independent open-source project written from scratch. It is not
affiliated with Apple, and it contains no code or assets from any other AirPlay
sender. AirPlay and HomePod are trademarks of Apple Inc.

> Status: working prototype. Tested by ear on Windows 11 with a HomePod mini running
> software 27.2.1.

<p>
  <img src="docs/window-dark.png" alt="Ondina window, dark theme, settings open" width="300">
  <img src="docs/window-light.png" alt="Ondina window, light theme" width="300">
</p>

The window follows the Windows light/dark setting. While streaming, the keyboard volume
keys show this bar:

<img src="docs/volume-overlay.png" alt="On-screen volume bar" width="280">

## How it works

```
Windows mixer ──WASAPI loopback──▶ miniaudio (→ 44.1 kHz s16) ──▶ jitter buffer ──▶ pyatv RAOP ──▶ speaker
```

* **Capture**: [miniaudio](https://github.com/irmen/pyminiaudio) opens the output device
  in WASAPI *loopback* mode, so Ondina hears exactly what you hear, without a virtual
  audio driver. miniaudio also resamples the mixer's format (usually 48 kHz float) to
  the 44.1 kHz 16-bit stereo that AirPlay expects.
* **Buffer**: a small jitter buffer (default 20 ms) sits between the sound card clock
  and the network clock. It sends silence if it runs dry and drops old audio if it
  grows, so the delay can't creep up over time.
* **Streaming**: [pyatv](https://github.com/postlund/pyatv) handles discovery (its own
  mDNS, so Apple Bonjour is not required), the AirPlay 2 / RAOP session, pairing-free
  "transient" authentication, and volume.

Ondina adds two small hooks to pyatv: it lets `stream_file()` take a live source
instead of a file, and it makes the receiver buffer configurable (pyatv uses a fixed
1.5 s).

## Install

Requires Windows 10/11 and Python 3.10+.

```powershell
git clone https://github.com/<you>/ondina
cd ondina
python -m venv .venv
.venv\Scripts\pip install -e .
```

## Use

### Window and tray icon

```powershell
ondina-gui              # window + icon next to the clock
ondina-gui --hidden     # icon only (good for starting with Windows)
```

Pick the speaker, the delay and the volume, then press **Play**. Closing the window
keeps Ondina running next to the clock. Its icon turns teal while playing; click it to
open the window again, or right-click it to play/stop, switch speaker, change the volume
or quit. Ondina remembers your choices in `%APPDATA%\Ondina\settings.json`.

Options (in the window):

| Option | What it does |
| --- | --- |
| Mute the PC speakers while streaming | On by default. Otherwise you hear everything twice: from the PC at once and from the speaker a moment later. Capture keeps working while muted. Ondina puts the mute back as it found it, also after a crash. |
| Volume keys control the speaker | On by default. While streaming, the keyboard volume keys (up, down, mute) change the AirPlay speaker instead of the PC, with a small on-screen bar. When nothing is streaming they work as usual. |
| Also Ctrl+Alt+Up / Down / M | For keyboards without volume keys. |
| Volume step | 2, 4, 5 or 10 per key press. |
| Start playing when Ondina opens | Connects to the last speaker on start. |
| Start with Windows | Adds Ondina (hidden, in the tray) to your Windows sign-in apps. |

If the speaker can't be found, or the connection drops (Wi-Fi hiccup, speaker
restarting), Ondina keeps trying again after 2, 5, 10, 20 and then every 30 seconds.
If the speaker is reachable but closes the session, another sender (TuneBlade, an
iPhone, another PC) has taken it: Ondina stops and says so instead of fighting for it.

### Command line

```powershell
ondina list                        # AirPlay receivers on the network
ondina sources                     # output devices that can be captured
ondina play "Camera Da Letto"      # stream the default output device
ondina play 192.168.32.101 --volume 30 --latency 500
```

While playing: `+` / `-` change the speaker volume, `q` stops.

| Option | Meaning |
| --- | --- |
| `--volume N` | starting speaker volume, 0–100 |
| `--latency MS` | receiver buffer (default 1500); see [Latency](#latency) |
| `--buffer MS` | PC jitter buffer (default 20) |
| `--source NAME` | capture a specific output device instead of the default one |
| `--duration S` | stop after S seconds |

`list --host <ip>` asks a single address directly, which helps when multicast discovery
is blocked (for example by some VPN adapters).

## Latency

Total delay = **PC part** (capture + jitter buffer) + **receiver buffer** + speaker
output.

| Part | Measured / set | How to change it |
| --- | --- | --- |
| Capture (WASAPI loopback period) | 10 ms | fixed in `capture.py` (`period_ms`) |
| Jitter buffer | 15–40 ms, mean ~37 ms | `--buffer` |
| Receiver buffer | 1500 ms default, 250 ms tested stable | `--latency` |
| HomePod render time | 70 ms (reported by the HomePod in `arrivalToRenderLatencyMs`) | — |
| Network (wired/Wi-Fi LAN) | a few ms | use Ethernet for the PC |

So, by default about **1.6 s**; with `--latency 250` about **0.35 s**. The PC part is
measured live by `ondina play` (it prints it every few seconds). The receiver part is
the RTP delay announced to the speaker in sync packets.

To measure the full end-to-end delay acoustically, put a microphone next to the
speaker and run:

```powershell
ondina latency-test "Camera Da Letto" --latency 250 --volume 40 --mic "Microfono"
```

It sends short clicks straight into the stream and times when the microphone hears
them (network + receiver part; add the PC part printed by `play`).

How to reduce latency:

1. `--latency 250`–`500`. Lower values leave less room for Wi-Fi hiccups: if you hear
   dropouts, raise it. AirPlay 2 receivers advertise 250 ms as their minimum.
2. Keep `--buffer` at 10–20 ms. It only needs to absorb thread-scheduling jitter.
3. Use Ethernet for the PC, and a 5 GHz network for the speaker.
4. Close other AirPlay senders. A HomePod accepts one sender at a time: if another
   program (or a phone) starts streaming to it, Ondina's session is closed.

For video in sync (films, YouTube), 1.5 s is too much. Either use `--latency 250`, or
add a matching audio delay in the video player.

## Compatibility notes

* **HomePod / HomePod mini (27.x)**: works, no pairing needed. Recent HomePod software
  refuses senders whose RTSP User-Agent is not Apple-like; pyatv identifies itself as
  `AirPlay/550.10`, which is accepted.
* **Sonos (AirPlay 2)**: discovered and should work (it accepts third-party senders),
  but not yet tested with Ondina.
* **Apple TV**: usually refuses third-party senders unless "Allow access: Everyone"
  is set and the device is paired; not supported yet.

## Limitations and roadmap

* No installer yet: install with pip (see above).
* One receiver at a time (multi-room needs synchronised timing across receivers).
* No ALAC compression: audio is sent as uncompressed PCM (about 1.4 Mbit/s), which is
  fine on a home LAN.
* No video. AirPlay screen mirroring uses Apple's FairPlay protection, and HomePods
  have no screen. Sending a video *URL* to an Apple TV would be a separate feature, and
  it depends on the Apple TV accepting the sender.

## Licences

Ondina is MIT-licensed (see [LICENSE](LICENSE)). Dependencies:

| Package | Licence |
| --- | --- |
| pyatv | MIT |
| miniaudio (pyminiaudio + miniaudio C library) | MIT (library: MIT-0 / public domain) |
| srptools (via pyatv) | BSD-3-Clause |
| zeroconf (via pyatv) | LGPL-2.1, used as an unmodified library |
| cryptography (via pyatv) | Apache-2.0 / BSD |
| pystray | LGPL-3.0, used unmodified |
| pycaw, comtypes | MIT |
| sv-ttk | MIT |
| darkdetect | BSD-3-Clause |
| Pillow | MIT-CMU (HPND) |
| certifi (via requests) | MPL-2.0, unmodified |
| everything else pulled in | MIT, BSD, Apache-2.0 or PSF |

## In italiano

Ondina manda l'audio del PC Windows a un altoparlante AirPlay (HomePod, Sonos…) in
tempo reale, con il volume regolabile da tastiera (`+` / `-`). È scritto da zero e
non contiene codice di altri programmi. Avvio rapido:
`ondina-gui` apre la finestra e mette l'icona vicino all'orologio. Durante lo
streaming silenzia le casse del PC, i tasti del volume regolano l'altoparlante, si
riconnette da solo se la connessione cade e può avviarsi con Windows;
da riga di comando: `ondina list`, poi `ondina play "Camera Da Letto" --latency 500`.
