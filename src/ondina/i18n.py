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
        "eq": "Equalizer",
        "eq_bass": "Bass",
        "eq_mid": "Middle",
        "eq_treble": "Treble",
        "eq_flat": "Flat",
        "gaming": "🎮  Gaming mode",
        "gaming_hint": "Lowest delay (≈ {} s). Experimental: needs a strong network.",
        "gaming_latency": "Speaker buffer in gaming mode",
        "gaming_weak": "The connection with {} is not steady enough for gaming mode: "
        "you may hear dropouts.",
        "gaming_off": "Turn gaming mode off",
        "gaming_unstable": "{} ms (unstable: may drop audio)",
        "gaming_recommended": " (recommended)",
        "linktest": "Test the connection…",
        "lt_title": "Connection test",
        "lt_intro": "Checks the network path to the selected speakers: 20 pings and "
        "10 connections each. It plays nothing.",
        "lt_deep": "Also stream 15 s of silence (more precise; takes over the "
        "speakers for those seconds)",
        "lt_start": "Start test",
        "lt_close": "Close",
        "lt_running": "Testing {}…",
        "lt_pc_eth": "PC: wired (Ethernet).",
        "lt_pc_wifi": "PC: Wi-Fi \"{}\", signal {}%.",
        "lt_pc_wifi_weak": " The PC's own Wi-Fi is weak: move closer to the router or "
        "use a cable.",
        "lt_detail": "Lost {} · response {} ms (worst {} ms)",
        "lt_lost_none": "no packets lost",
        "lt_lost_pct": "{}% packets lost",
        "lt_suggest": "Suggested delay: {} ms",
        "lt_use": "Use {} ms",
        "lt_failed": "Test failed: {}",
        "q_3": "Good connection",
        "q_2": "Fair connection",
        "q_1": "Weak connection",
        "q_0": "Poor connection",
        "q_-1": "No data yet",
        "q_reason_loss": "the speaker is losing packets (weak Wi-Fi?)",
        "q_reason_rtt": "the speaker answers slowly",
        "q_reason_jitter": "response times jump around (busy or weak Wi-Fi)",
        "advice": "Weak connection with {}: a delay of {} ms would avoid dropouts.",
        "use_ms": "Use {} ms",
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
        "eq": "Equalizzatore",
        "eq_bass": "Bassi",
        "eq_mid": "Medi",
        "eq_treble": "Alti",
        "eq_flat": "Piatto",
        "gaming": "🎮  Modalità gioco",
        "gaming_hint": "Ritardo minimo (≈ {} s). Sperimentale: serve una rete stabile.",
        "gaming_latency": "Buffer dell'altoparlante in modalità gioco",
        "gaming_weak": "La connessione con {} non è abbastanza stabile per la modalità "
        "gioco: potresti sentire delle interruzioni.",
        "gaming_off": "Disattiva la modalità gioco",
        "gaming_unstable": "{} ms (instabile: può perdere audio)",
        "gaming_recommended": " (consigliato)",
        "linktest": "Test della connessione…",
        "lt_title": "Test della connessione",
        "lt_intro": "Controlla la rete verso gli altoparlanti selezionati: 20 ping e "
        "10 connessioni ciascuno. Non riproduce nulla.",
        "lt_deep": "Invia anche 15 s di silenzio (più preciso; occupa gli "
        "altoparlanti per quei secondi)",
        "lt_start": "Avvia il test",
        "lt_close": "Chiudi",
        "lt_running": "Provo {}…",
        "lt_pc_eth": "PC: collegato via cavo (Ethernet).",
        "lt_pc_wifi": "PC: Wi-Fi \"{}\", segnale {}%.",
        "lt_pc_wifi_weak": " Il Wi-Fi del PC è debole: avvicinati al router o usa "
        "un cavo.",
        "lt_detail": "{} · risposta {} ms (peggiore {} ms)",
        "lt_lost_none": "nessun pacchetto perso",
        "lt_lost_pct": "{}% di pacchetti persi",
        "lt_suggest": "Ritardo consigliato: {} ms",
        "lt_use": "Usa {} ms",
        "lt_failed": "Test non riuscito: {}",
        "q_3": "Connessione buona",
        "q_2": "Connessione discreta",
        "q_1": "Connessione debole",
        "q_0": "Connessione scarsa",
        "q_-1": "Ancora nessun dato",
        "q_reason_loss": "l'altoparlante perde pacchetti (Wi-Fi debole?)",
        "q_reason_rtt": "l'altoparlante risponde lentamente",
        "q_reason_jitter": "i tempi di risposta variano molto (Wi-Fi debole o occupato)",
        "advice": "Connessione debole con {}: un ritardo di {} ms eviterebbe le interruzioni.",
        "use_ms": "Usa {} ms",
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


def decimal(value: float, digits: int = 1) -> str:
    text = f"{value:.{digits}f}"
    return text.replace(".", ",") if LANG == "it" else text
