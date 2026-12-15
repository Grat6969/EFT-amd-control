"""Ctrl+Alt+L: a picture of your loadout.

Press it on Tarkov's gear screen (or while inspecting your gun) and RaidReady
captures the game window, the same way the price check reads the screen, and
saves it as a JPEG (see kits.LoadoutShots). Nothing is read or changed in the
game; it's a screenshot taken only when you press the key.

JPEGs are made with Windows' own image encoder (the same Windows Runtime
package the price check's OCR uses). If that isn't available, the picture is
saved as a PNG instead: bigger, but it always works.
"""

from __future__ import annotations

import logging
import struct
import zlib
from typing import Iterable, Tuple

log = logging.getLogger(__name__)


class LoadoutError(RuntimeError):
    pass


def is_black(bgra: bytes, step: int = 4099) -> bool:
    """True when the capture is (nearly) all black: Tarkov in exclusive
    fullscreen, which Windows captures as a black picture."""
    sample = bgra[::step]
    return not sample or max(sample) <= 8


def encode_png(bgra: bytes, w: int, h: int) -> bytes:
    """Top-down BGRA pixels as a PNG (standard library only)."""
    if len(bgra) < w * h * 4 or w <= 0 or h <= 0:
        raise ValueError("bad image size")
    rgb = bytearray(w * h * 3)
    rgb[0::3] = bgra[2:w * h * 4:4]
    rgb[1::3] = bgra[1:w * h * 4:4]
    rgb[2::3] = bgra[0:w * h * 4:4]
    row = w * 3
    raw = b"".join(b"\x00" + bytes(rgb[r * row:(r + 1) * row]) for r in range(h))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def encode_jpeg(bgra: bytes, w: int, h: int) -> bytes:
    """Top-down BGRA pixels as a JPEG, with Windows' encoder (Windows only)."""
    import asyncio

    from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapEncoder, BitmapPixelFormat
    from winrt.windows.storage.streams import DataReader, InMemoryRandomAccessStream

    async def run() -> bytes:
        stream = InMemoryRandomAccessStream()
        encoder = await BitmapEncoder.create_async(BitmapEncoder.jpeg_encoder_id, stream)
        pixels = bgra if len(bgra) == w * h * 4 else bytes(bgra[:w * h * 4])
        encoder.set_pixel_data(BitmapPixelFormat.BGRA8, BitmapAlphaMode.IGNORE, w, h, 96.0, 96.0, pixels)
        await encoder.flush_async()
        size = int(stream.size)
        reader = DataReader(stream.get_input_stream_at(0))
        await reader.load_async(size)
        buf = bytearray(size)
        reader.read_bytes(buf)
        return bytes(buf)

    data = asyncio.run(run())
    if not data.startswith(b"\xff\xd8"):
        raise ValueError("the encoder didn't return a JPEG")
    return data


def encode(bgra: bytes, w: int, h: int) -> Tuple[bytes, str]:
    """(file bytes, extension): a JPEG if Windows can make one, else a PNG."""
    try:
        return encode_jpeg(bgra, w, h), "jpg"
    except Exception as exc:
        log.info("JPEG encoder unavailable (%s); saving the loadout as PNG", exc)
        return encode_png(bgra, w, h), "png"


def capture_game(process_names: Iterable[str]) -> Tuple[bytes, int, int]:
    """The focused Tarkov window as top-down BGRA pixels."""
    from .screen import ScreenSampler
    from .winproc import game_state

    running, focused = game_state(process_names)
    if not running:
        raise LoadoutError("Tarkov isn't running.")
    if not focused:
        raise LoadoutError("Tarkov isn't the window in front. Click into the game and press Ctrl+Alt+L again.")
    sampler = ScreenSampler()
    x, y, w, h = sampler.target_rect()
    bgra, w, h = sampler.grab(x, y, w, h)
    if is_black(bgra):
        raise LoadoutError("The picture came out black: Tarkov is in exclusive fullscreen. "
                           "Set Screen mode to Borderless in Tarkov's graphics settings.")
    return bgra, w, h
