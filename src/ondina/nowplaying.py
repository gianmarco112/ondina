"""What is playing on the PC, read from Windows' media controls (SMTC).

Spotify, browsers (YouTube, ...), the Media Player and most music apps report
their current track to Windows; it is what the volume flyout shows. Ondina
forwards it to the speaker, which shows it in the Home app and can tell it
via Siri.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable, Optional

_LOGGER = logging.getLogger(__name__)

Track = tuple[str, str, str]  # title, artist, album


async def current_track() -> Optional[Track]:
    """The track of Windows' current media session, or None."""
    from winrt.windows.media.control import (
        GlobalSystemMediaTransportControlsSessionManager as Manager,
    )

    manager = await Manager.request_async()
    session = manager.get_current_session()
    if session is None:
        return None
    props = await session.try_get_media_properties_async()
    if props is None or not props.title:
        return None
    return (props.title or "", props.artist or "", props.album_title or "")


async def watch(on_change: Callable[[Track], Awaitable[None]], every: float = 2.0):
    """Call on_change whenever the current track changes (runs until cancelled)."""
    last: Optional[Track] = None
    while True:
        try:
            track = await current_track()
        except Exception:  # WinRT not available, or a session vanished
            _LOGGER.debug("Reading media session failed", exc_info=True)
            track = None
        if track and track != last:
            last = track
            try:
                await on_change(track)
            except Exception:
                _LOGGER.debug("Sending track failed", exc_info=True)
        await asyncio.sleep(every)
