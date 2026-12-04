"""Media control: the keys on a keyboard, and Spotify links."""

from __future__ import annotations

import re

from app.agent.tools import Param, Risk, Tool, ToolError
from app.apps.system import MEDIA_KEYS, SystemOps

MAX_PRESSES = 10
SPOTIFY_URI = re.compile(r"^spotify:(track|album|playlist|artist|show|episode|user|search):[A-Za-z0-9_%:.\-+]{1,200}$")
SPOTIFY_URL = re.compile(r"^https://open\.spotify\.com/(intl-[a-z]{2,3}/)?(track|album|playlist|artist|show|episode)/([A-Za-z0-9]{10,40})(\?[A-Za-z0-9=&_%\-]*)?$")

ACTIONS = {
    "play_pause": "Play / pause", "next": "Next track", "previous": "Previous track", "stop": "Stop",
    "volume_up": "Volume up", "volume_down": "Volume down", "mute": "Mute / unmute",
}


def spotify_uri(target: str) -> str:
    """A spotify: link made from what was given, or ToolError. Nothing else is ever opened here."""
    text = (target or "").strip()
    if SPOTIFY_URI.match(text):
        return text
    match = SPOTIFY_URL.match(text)
    if match:
        return f"spotify:{match.group(2)}:{match.group(3)}"
    raise ToolError("Give a Spotify link (open.spotify.com/...) or a spotify: link.")


def media_tools(ops: SystemOps) -> list[Tool]:
    def control(args: dict) -> str:
        action = str(args["action"]).strip().lower().replace(" ", "_").replace("/", "_")
        if action not in MEDIA_KEYS:
            raise ToolError("Unknown action. Use one of: " + ", ".join(ACTIONS))
        times = int(args.get("times", 1))
        if times < 1 or times > MAX_PRESSES:
            raise ToolError(f"times must be between 1 and {MAX_PRESSES}.")
        for _ in range(times):
            ops.media_key(action)
        return f"{ACTIONS[action]}{' x' + str(times) if times > 1 else ''} sent to whatever is playing. I can't see whether it changed."

    def open_spotify(args: dict) -> str:
        uri = spotify_uri(args["link"])
        ops.open_target(uri)
        return ("Opened it in Spotify. Spotify may only open the page; "
                "if nothing starts, a play/pause media key will start it. I can't see what is playing.")

    return [
        Tool("media_control", "Press a media key: play/pause, next, previous, stop, volume up/down, mute. "
             "It controls whatever app is playing; it can't see the result.", Risk.CHANGE, control,
             {"action": Param("string", "One of: " + ", ".join(ACTIONS)),
              "times": Param("integer", f"How many presses, 1 to {MAX_PRESSES}. Default 1.", required=False)},
             summarise=lambda a: f"Media: {ACTIONS.get(str(a.get('action', '')).replace(' ', '_'), a.get('action', ''))}"
             + (f" x{a['times']}" if a.get("times", 1) != 1 else ""), job="media"),
        Tool("open_spotify", "Open a Spotify track, album, playlist, artist or search in the Spotify app. Use it ONLY "
             "when the person asks for Spotify by name; for a song file on the computer use open_file. Only Spotify "
             "links are accepted.", Risk.CHANGE, open_spotify,
             {"link": Param("string", "A Spotify link, e.g. https://open.spotify.com/track/... or spotify:search:lofi")},
             summarise=lambda a: f"Open in Spotify: {str(a.get('link', ''))[:80]}", job="media"),
    ]
