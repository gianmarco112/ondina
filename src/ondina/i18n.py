"""User interface text, in English and Italian (picked from the Windows language)."""

from __future__ import annotations

import locale
import sys

_TEXT = {
    "en": {
        "receivers": "Speakers",
        "receivers_hint": "Pick one or more: they play together.",
        "source": "Audio from",
        "default_source": "Whole PC (default output)",
        "app_source": "Only {}",
        "latency": "Delay",
        "latency_fmt": "{} ms",
        "latency_low": "{} ms (lowest)",
        "latency_safe": "{} ms (most stable)",
        "volume": "Volume",
        "play": "Play",
        "stop": "Stop",
        "refresh": "Refresh",
        "settings": "Settings",
        "sec_sound": "Sound",
        "sec_auto": "Automatic",
        "sec_keys": "Keys and remote",
        "sec_system": "System",
        "autoplay": "Start playing when Ondina opens",
        "auto_connect": "Connect when the PC plays sound",
        "auto_release": "Free the speakers after silence",
        "release_never": "Never",
        "release_min": "{} min",
        "mute_pc": "Mute the PC speakers while streaming",
        "keys": "Volume keys control the speakers",
        "ctrl_alt": "Also Ctrl+Alt+Up / Down / M",
        "step": "Volume step",
        "remote": "Speaker controls (tap to pause, next track)",
        "nowplaying": "Show the song title on the speakers",
        "autostart": "Start with Windows",
        "calibrate": "Measure the delay…",
        "searching": "Looking for speakers…",
        "none_found": "No speakers found. Check the network, then Refresh.",
        "found": "{} speakers found.",
        "idle": "Stopped.",
        "connecting": "Connecting to {}…",
        "waiting": "Can't reach {}. Trying again in {} s…",
        "playing": "Playing on {} · delay ≈ {} s",
        "receiver_closed": "{} closed the session: another app or device "
        "(e.g. TuneBlade or an iPhone) is using it.",
        "receiver_lost": "Lost the connection to {}.",
        "pairing_failed": "Pairing with {} failed: check the PIN and try again.",
        "error": "Error: {}",
        "error_on": "{}: {}",
        "show": "Show Ondina",
        "play_on": "Play on {}",
        "choose": "Speakers",
        "vol_up": "Volume up",
        "vol_down": "Volume down",
        "quit": "Quit",
        "still_running": "Ondina is still running next to the clock.",
        "pick_first": "Choose a speaker first.",
        "muted": "muted",
        "autostart_failed": "Could not change start with Windows: {}",
        "mute_failed": "Could not mute the PC speakers: {}",
        "auto_connected": "Sound detected: connecting.",
        "auto_released": "Silence: speakers freed.",
        "pair_title": "Pairing",
        "pair_ask": "{} asks for a PIN before it accepts Ondina.\n\n"
        "Start pairing? A PIN will appear on its screen.",
        "pair_pin": "Type the PIN shown by {}:",
        "paired": "Paired with {}.",
        "cal_title": "Measure the delay",
        "cal_intro": "Ondina will play 5 short clicks on {} at the volume set "
        "in the window, and listen for them with the microphone below.\n\n"
        "Put the microphone (or the laptop) next to the speaker.",
        "cal_mic": "Microphone",
        "cal_default_mic": "Default microphone",
        "cal_start": "Start",
        "cal_cancel": "Cancel",
        "cal_running": "Measuring the delay…",
        "cal_result": "Measured delay: {} s (PC part included).\n\n"
        "Clicks heard: {} of 5.",
        "cal_failed": "No click was heard. Move the microphone closer or raise "
        "the volume, then try again.",
    },
    "it": {
        "receivers": "Altoparlanti",
        "receivers_hint": "Scegline uno o più: suonano insieme.",
        "source": "Audio da",
        "default_source": "Tutto il PC (uscita predefinita)",
        "app_source": "Solo {}",
        "latency": "Ritardo",
        "latency_fmt": "{} ms",
        "latency_low": "{} ms (minimo)",
        "latency_safe": "{} ms (più stabile)",
        "volume": "Volume",
        "play": "Riproduci",
        "stop": "Ferma",
        "refresh": "Aggiorna",
        "settings": "Impostazioni",
        "sec_sound": "Audio",
        "sec_auto": "Automatico",
        "sec_keys": "Tasti e telecomando",
        "sec_system": "Sistema",
        "autoplay": "Avvia la riproduzione all'apertura",
        "auto_connect": "Collegati quando il PC riproduce audio",
        "auto_release": "Libera gli altoparlanti dopo un silenzio",
        "release_never": "Mai",
        "release_min": "{} min",
        "mute_pc": "Silenzia le casse del PC durante lo streaming",
        "keys": "I tasti del volume regolano gli altoparlanti",
        "ctrl_alt": "Anche Ctrl+Alt+Su / Giù / M",
        "step": "Passo del volume",
        "remote": "Comandi dall'altoparlante (tocco per pausa, brano successivo)",
        "nowplaying": "Mostra il titolo del brano sugli altoparlanti",
        "autostart": "Avvia con Windows",
        "calibrate": "Misura il ritardo…",
        "searching": "Cerco gli altoparlanti…",
        "none_found": "Nessun altoparlante trovato. Controlla la rete e premi Aggiorna.",
        "found": "Altoparlanti trovati: {}.",
        "idle": "Fermo.",
        "connecting": "Mi collego a {}…",
        "waiting": "{} non risponde. Riprovo tra {} s…",
        "playing": "In riproduzione su {} · ritardo ≈ {} s",
        "receiver_closed": "{} ha chiuso la sessione: lo sta usando un altro "
        "programma o dispositivo (es. TuneBlade o un iPhone).",
        "receiver_lost": "Connessione con {} persa.",
        "pairing_failed": "Abbinamento con {} non riuscito: controlla il PIN e riprova.",
        "error": "Errore: {}",
        "error_on": "{}: {}",
        "show": "Mostra Ondina",
        "play_on": "Riproduci su {}",
        "choose": "Altoparlanti",
        "vol_up": "Alza volume",
        "vol_down": "Abbassa volume",
        "quit": "Esci",
        "still_running": "Ondina resta attivo vicino all'orologio.",
        "pick_first": "Scegli prima un altoparlante.",
        "muted": "muto",
        "autostart_failed": "Non riesco a cambiare l'avvio con Windows: {}",
        "mute_failed": "Non riesco a silenziare le casse del PC: {}",
        "auto_connected": "Audio rilevato: mi collego.",
        "auto_released": "Silenzio: altoparlanti liberati.",
        "pair_title": "Abbinamento",
        "pair_ask": "{} chiede un PIN prima di accettare Ondina.\n\n"
        "Vuoi abbinarlo? Sul suo schermo comparirà un PIN.",
        "pair_pin": "Scrivi il PIN mostrato da {}:",
        "paired": "Abbinato con {}.",
        "cal_title": "Misura il ritardo",
        "cal_intro": "Ondina farà 5 brevi clic su {} al volume impostato nella "
        "finestra e li ascolterà con il microfono qui sotto.\n\n"
        "Metti il microfono (o il portatile) vicino all'altoparlante.",
        "cal_mic": "Microfono",
        "cal_default_mic": "Microfono predefinito",
        "cal_start": "Avvia",
        "cal_cancel": "Annulla",
        "cal_running": "Misuro il ritardo…",
        "cal_result": "Ritardo misurato: {} s (parte del PC inclusa).\n\n"
        "Clic sentiti: {} su 5.",
        "cal_failed": "Nessun clic sentito. Avvicina il microfono o alza il "
        "volume, poi riprova.",
    },
}


def _language() -> str:
    try:
        lang = locale.getlocale()[0] or ""
    except Exception:
        lang = ""
    if not lang and sys.platform == "win32":
        import ctypes

        lang = locale.windows_locale.get(
            ctypes.windll.kernel32.GetUserDefaultUILanguage(), ""
        )
    return "it" if lang.lower().startswith("it") else "en"


LANG = _language()
T = _TEXT[LANG]


def seconds(value: float) -> str:
    text = f"{value:.2f}"
    return text.replace(".", ",") if LANG == "it" else text
