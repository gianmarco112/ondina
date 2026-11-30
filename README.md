<div align="center">

<img src="https://capsule-render.vercel.app/api?type=waving&amp;color=0:0F766E,100:38BDF8&amp;height=180&amp;section=header&amp;text=Ondina&amp;fontSize=65&amp;fontColor=FFFFFF&amp;fontAlignY=42" alt="Ondina" width="100%">

<h3>Your Windows audio. Your AirPlay speakers.</h3>

Stream everything your PC plays to HomePod, HomePod mini and other AirPlay receivers, live, with volume control.

[![Download Ondina](https://img.shields.io/badge/Download-Ondina-0F766E?style=for-the-badge&logo=github&logoColor=white)](https://github.com/gianmarco112/ondina/releases)

[![Windows](https://img.shields.io/badge/Windows-10%20%2F%2011-0078D4?style=flat-square)](#install)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)](#install)
[![License](https://img.shields.io/badge/License-MIT-0D9488?style=flat-square)](LICENSE)
[![Release](https://img.shields.io/github/v/release/gianmarco112/ondina?style=flat-square&color=0D9488)](https://github.com/gianmarco112/ondina/releases)

[Features](#features) · [Install](#install) · [Usage](#use) · [Latency](#latency) · [Compatibility](#compatibility-notes) · [Italiano](#in-italiano)

</div>

> [!NOTE]
> **Working prototype.** Tested by ear on Windows 11 with a HomePod mini running software 27.2.1. Some features still require [real-device testing](#not-yet-tested-on-real-devices).

## Preview

<table>
  <tr>
    <td align="center" width="50%"><img src="docs/window-dark.png" alt="Ondina window, dark theme, settings open" width="300"></td>
    <td align="center" width="50%"><img src="docs/window-light.png" alt="Ondina window, light theme" width="300"></td>
  </tr>
  <tr>
    <td align="center"><b>Dark mode</b></td>
    <td align="center"><b>Light mode</b></td>
  </tr>
</table>

The window follows the Windows light/dark setting.

<p align="center">
  <img src="docs/volume-overlay.png" alt="On-screen volume bar" width="280"><br>
  <sub>On-screen volume controls while streaming</sub>
</p>

## Features

| Audio | Everyday use |
| :--- | :--- |
| 🎧 Whole-PC or single-app audio capture | 🎛️ Keyboard volume controls and tray icon |
| 🔊 Multi-room streaming (best-effort sync) | ⚡ Automatic connection and reconnection |
| 🎮 Experimental low-latency gaming mode | 🎵 Media metadata and speaker controls |
| 📶 Connection quality and delay measurement | 🖥️ Windows light/dark theme |
| 🎚️ Three-band equaliser (bass, middle, treble) | 💾 Settings remembered per speaker |

## Install

### Installer

Download `Ondina-<version>-setup.exe` from
[Releases](https://github.com/gianmarco112/ondina/releases). It installs for your
user only (no administrator rights). A portable zip is there too.

> [!WARNING]
> **Windows SmartScreen message on first run.** Ondina's installer is not
> code-signed yet, so Windows shows a blue window:
>
> *"Windows protected your PC — Microsoft Defender SmartScreen prevented an
> unrecognized app from starting. Running this app might put your PC at risk."*
>
> This is expected for new, unsigned apps. To continue, click **More info**, check
> that the app is `Ondina-…-setup.exe`, then click **Run anyway**. The source code and
> the build that produced the installer are public: the installer is made by
> [GitHub Actions](https://github.com/gianmarco112/ondina/actions) from this repository.

### From source

Windows 10/11 · Python 3.10+

```powershell
git clone https://github.com/gianmarco112/ondina
cd ondina
python -m venv .venv
.venv\Scripts\pip install -e .
```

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

Ondina adds a few small hooks to pyatv: it lets `stream_file()` take a live source
instead of a file, makes the receiver buffer configurable (pyatv uses a fixed 1.5 s),
keeps a handle on each session (to notice when a speaker closes it, and to update the
song title mid-stream), and uses one DACP identity so speakers can send commands back.

## Use

### Window and tray icon

```powershell
ondina-gui              # window + icon next to the clock
ondina-gui --hidden     # icon only (good for starting with Windows)
```

Tick one or more speakers, then press **Play**: several speakers play together
(multi-room). Closing the window keeps Ondina running next to the clock. Its icon turns
teal while playing; click it to open the window again, or right-click it to play/stop,
switch speakers on and off, change the volume or quit. Ondina remembers your choices in
`%APPDATA%\Ondina\settings.json`.

Options (in the window):

| Option | What it does |
| --- | --- |
| Mute the PC speakers while streaming | On by default. Otherwise you hear everything twice: from the PC at once and from the speaker a moment later. Capture keeps working while muted. Ondina puts the mute back as it found it, also after a crash. |
| Volume keys control the speaker | On by default. While streaming, the keyboard volume keys (up, down, mute) change the AirPlay speaker instead of the PC, with a small on-screen bar. When nothing is streaming they work as usual. |
| Also Ctrl+Alt+Up / Down / M | For keyboards without volume keys. |
| Volume step | 2, 4, 5 or 10 per key press. |
| Audio from | The whole PC (an output device), or **only one app** (for example Spotify) while notifications and calls stay on the PC. Single-app capture needs Windows 10 version 2004 or later. |
| Connect when the PC plays sound | Ondina waits next to the clock and connects by itself as soon as something plays. |
| Free the speakers after silence | After 2, 5, 10 or 30 minutes of silence Ondina disconnects, so an iPhone or another PC can use the speakers. With the option above, it reconnects at the next sound. |
| Start playing when Ondina opens | Connects to the last speakers on start. |
| Speaker controls | Tapping a HomePod (pause/play) or using next/previous on it controls the app playing on the PC, through the Windows media keys. |
| Show the song title | The title, artist and album that Windows shows in its media controls (Spotify, YouTube in a browser, ...) are sent to the speakers, which show them in the Home app. |
| Measure the delay | Plays 5 short clicks on the first selected speaker and times them with a microphone placed next to it. |
| Start with Windows | Adds Ondina (hidden, in the tray) to your Windows sign-in apps. |

### Gaming mode (experimental)

The **Gaming mode** switch under the volume cuts every buffer Ondina controls:

| | Normal | Gaming |
| --- | --- | --- |
| Capture period | 10 ms | 5 ms |
| PC buffer | 20 ms | 5 ms |
| Speaker buffer | 250–1500 ms | 50 / 100 / 150 ms (default 100) |
| Windows timer | default (~15.6 ms ticks) | 1 ms ticks while streaming |

pyatv normally tells AirPlay 2 speakers that it never buffers less than 250 ms;
Ondina announces its own, smaller buffer instead. A HomePod mini (software 27.2.1)
accepted 150, 100, 50 and even 30 ms in a 10-second test with silence: the session
held and no packet had to be resent. Measured with a microphone next to it
(*Measure the delay*, 5 of 5 clicks heard each time), it does honour the smaller buffer:

| Mode | Speaker buffer | Measured delay |
| --- | --- | --- |
| Normal | 250 ms | 0.50 s |
| Gaming | 100 ms | 0.25 s |
| Gaming | 50 ms | 0.15 s, but only 3 of 5 clicks heard: late packets are dropped |

> [!WARNING]
> **Gaming mode is experimental.** 100 ms is the default; 50 ms is offered but marked unstable.

Expect about 0.25 s in total in gaming mode (PC + buffer + the HomePod's own output),
not the 20–30 ms of a wired headset: AirPlay is built for music, not games. Fine for
casual and strategy games and for videos; rhythm games and shooters will still feel
late. A tiny buffer cannot hide network hiccups, so gaming mode needs a strong link:
if the bars drop, Ondina says so and offers to turn gaming mode off.

### Connection quality

Next to each speaker, three bars show how well the network is doing while you stream
(hover them for details): how many packets the speaker had to ask for again, and how
fast it answers. If a link stays weak for 15 seconds, Ondina suggests a longer delay
and offers a **Use N ms** button.

**Settings → Test the connection** checks the selected speakers without playing
anything: 20 pings and 10 connections each, plus how the PC itself is connected
(cable, or Wi-Fi with its signal strength). It grades each link and suggests the
shortest delay that should not drop out. The optional deep test streams 15 seconds of
silence and counts real packet losses, which is more precise.

The grades are rules of thumb for a home network:

| | Good | Fair | Weak | Poor |
| --- | --- | --- | --- | --- |
| Packets asked again | ≤ 0.2 % | ≤ 1 % | ≤ 5 % | more |
| Median response | ≤ 30 ms | ≤ 80 ms | ≤ 200 ms | more |
| Spikes (90th percentile − median) | ≤ 60 ms | ≤ 150 ms | ≤ 300 ms | more |

The suggested delay is at least three slowest round trips plus 100 ms (so a lost
packet can be asked for and resent in time), and at least 500 / 1000 / 1500 ms with
0.5 / 3 / 10 % loss.

**Apple TV**: if a speaker asks for a PIN, Ondina offers to pair: the PIN appears on the
TV, you type it in Ondina once, and the pairing is remembered.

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
* **Sonos (AirPlay 2)**: works. Sonos speakers do not accept raw PCM, only ALAC or
  AAC, so Ondina reads each speaker's capabilities (`/info`) and sends Apple Lossless
  (uncompressed ALAC frames) where needed. Heard on a Symfonisk/Sonos table lamp.
* **Apple TV**: refuses unknown senders; Ondina can now pair with a PIN (see above),
  but this has not been tried on a real Apple TV yet.

## Not yet tested on real devices

> [!IMPORTANT]
> The features below are not fully validated on physical devices.

Tried on real devices so far: streaming to a HomePod mini and a Sonos table lamp,
volume keys, gaming mode and the delay measurement (see the table above), the quick
connection test. These were written and checked without playing sound (unit tests
with simulated speakers), and still need a real try:

* multi-room on two speakers at once, and how well they stay in sync;
* single-app capture;
* speaker controls (does the HomePod send its commands to Ondina?);
* the song title shown in the Home app;
* the equaliser, heard on a speaker;
* Apple TV pairing;
* the installer built by GitHub Actions;
* the live quality bars and the deep connection test.

## Limitations and roadmap

* Multi-room sync is best effort: every speaker gets the same audio at the same moment
  with the same buffer, but Ondina does not measure each speaker's own output delay, so
  speakers of different makes can be a few tens of milliseconds apart.
* No real compression: audio is sent as raw PCM, or as ALAC frames that carry the
  samples uncompressed (about 1.4 Mbit/s either way), which is fine on a home LAN.
* No video. AirPlay screen mirroring uses Apple's FairPlay protection, and HomePods
  have no screen. Sending a video *URL* to an Apple TV would be a separate feature, and
  it depends on the Apple TV accepting the sender.

### Fixes needed

* **Single instance.** Opening Ondina twice (for example start with Windows plus a
  click) gives two tray icons and two keyboard hooks fighting over the volume keys.
  A second launch should just bring the first window forward.
* **PC mute with single-app capture.** When only one app is captured, Ondina still
  mutes the whole PC, so notifications that should stay on the PC go silent too. It
  should mute only that app's audio session.
* **False auto-connect.** A notification sound longer than 0.4 s can trigger
  "Connect when the PC plays sound". Needs a higher threshold or longer hold, and a
  list of apps to ignore.
* **Tall settings panel.** With settings open the window is over 1000 px high and does
  not fit small screens. Needs scrolling or tabs.
* **No log file.** Nothing to look at when something fails on another PC. Add a log in
  `%APPDATA%\Ondina` and an "Open log" button.
* **Unsigned exe.** Windows SmartScreen warns on first run (see [Install](#install)
  for what to click). Options: a code-signing certificate, or SignPath Foundation's
  free signing for open-source projects.

### Planned

* Volume per speaker in multi-room (today each speaker remembers its own settings,
  but several speakers playing together share one volume).
* Delay offset per speaker, to line up different makes.
* Delay measurement that suggests the best setting instead of only showing a number.
* Update check against GitHub Releases.
* Keyboard shortcut to switch speakers.
* ALAC compression for weak Wi-Fi.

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
| winrt (pywinrt) | MIT |
| psutil | BSD-3-Clause |
| Pillow | MIT-CMU (HPND) |
| certifi (via requests) | MPL-2.0, unmodified |
| everything else pulled in | MIT, BSD, Apache-2.0 or PSF |

Build tools only (not part of the source): PyInstaller (GPL-2.0 with an exception that
allows distributing the built app under any licence) and Inno Setup (its own free
licence).

## In italiano

Ondina manda l'audio del PC Windows agli altoparlanti AirPlay (HomePod, Sonos…) in
tempo reale. È scritto da zero e non contiene codice di altri programmi.

- **Installazione**: scarica `Ondina-<versione>-setup.exe` dalle
  [Releases](https://github.com/gianmarco112/ondina/releases) (non servono i permessi
  di amministratore).
- **Avviso di Windows al primo avvio**: l'installer non è ancora firmato, quindi
  compare la finestra blu *"Windows ha protetto il PC — Microsoft Defender SmartScreen
  ha impedito l'avvio di un'app non riconosciuta"*. È normale per le app nuove non
  firmate: clicca **Ulteriori informazioni**, controlla che il file sia
  `Ondina-…-setup.exe` e poi **Esegui comunque**.
- **Uso**: spunta uno o più altoparlanti e premi *Riproduci*; più altoparlanti suonano
  insieme. Chiudendo la finestra Ondina resta vicino all'orologio.
- **Mentre suona**: le casse del PC vengono silenziate, i tasti del volume regolano gli
  altoparlanti, toccando l'HomePod metti in pausa o cambi brano sul PC, e il titolo del
  brano compare nell'app Casa.
- **Automatico**: può collegarsi da solo quando il PC riproduce audio, liberare gli
  altoparlanti dopo un silenzio, riconnettersi se la connessione cade e avviarsi con
  Windows.
- **Altro**: audio di una sola app (es. solo Spotify), equalizzatore a tre bande,
  impostazioni ricordate per ogni altoparlante, modalità gioco a basso ritardo,
  abbinamento con PIN per Apple TV, misura del ritardo con il microfono.
- **Sonos**: funziona; Ondina invia ALAC agli altoparlanti che non accettano PCM.
- Da riga di comando: `ondina list`, poi `ondina play "Camera Da Letto" --latency 500`.

Alcune funzioni non sono ancora state provate con altoparlanti veri: vedi
*Not yet tested on real devices*.

---

<div align="center">

**Ondina** · Independent open-source project · [MIT License](LICENSE)

<sub>Written from scratch. Not affiliated with Apple and containing no code or assets from any other AirPlay sender. AirPlay and HomePod are trademarks of Apple Inc.</sub>

</div>
