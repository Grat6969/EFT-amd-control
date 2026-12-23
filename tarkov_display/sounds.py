"""The short sounds RaidReady plays: your raid is about to start, your Scav is ready.

Made here (two or three soft notes) instead of using Windows' own sounds,
which many people have turned off. Windows only; silent everywhere else.
"""

from __future__ import annotations

import io
import logging
import math
import struct
import sys
import threading
import wave
from functools import lru_cache
from typing import List, Tuple

log = logging.getLogger(__name__)

RATE = 22050
VOLUME = 0.35
Note = Tuple[float, float, float]  # frequency (Hz), start and length (seconds)
SOUNDS: "dict[str, List[Note]]" = {
    # Two rising runs: hard to miss from another window.
    "raid": [(659.3, 0.00, 0.30), (784.0, 0.14, 0.30), (987.8, 0.28, 0.45),
             (659.3, 0.80, 0.30), (784.0, 0.94, 0.30), (987.8, 1.08, 0.60)],
    "scav": [(587.3, 0.00, 0.30), (880.0, 0.16, 0.50)],
}


@lru_cache(maxsize=None)
def wav(name: str) -> bytes:
    """One of the sounds as a WAV file."""
    notes = SOUNDS[name]
    total = int(RATE * (max(start + length for _, start, length in notes) + 0.05))
    samples = [0.0] * total
    for freq, start, length in notes:
        first, count = int(start * RATE), int(length * RATE)
        for i in range(count):
            t = i / RATE
            shape = min(1.0, t / 0.008) * math.exp(-5.0 * t / length) * min(1.0, (count - i) / (0.02 * RATE))
            samples[first + i] += shape * (math.sin(2 * math.pi * freq * t) + 0.25 * math.sin(4 * math.pi * freq * t))
    peak = max(abs(s) for s in samples) or 1.0
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes(struct.pack(f"<{total}h", *(int(32767 * VOLUME * s / peak) for s in samples)))
    return out.getvalue()


def play_now(name: str) -> None:
    """Play a sound and wait for it (raises where it can't)."""
    import winsound

    winsound.PlaySound(wav(name), winsound.SND_MEMORY | winsound.SND_NODEFAULT)


def play(name: str) -> bool:
    """Play a sound in the background; False where there's no way to."""
    if sys.platform != "win32" or name not in SOUNDS:
        return False

    def run() -> None:
        try:
            play_now(name)
        except Exception as exc:  # no speakers, say
            log.info("Couldn't play a sound: %s", exc)

    threading.Thread(target=run, name="Sound", daemon=True).start()
    return True
