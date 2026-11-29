"""Draw the app icon and write it as PNG, ICO and ICNS using only the standard library."""
import struct
import sys
import zlib
from pathlib import Path

TILE = (15, 118, 110)
BAR = (255, 255, 255)
BLOCKED = (255, 196, 188)
SAMPLES = 3
PNG_SIZES = (16, 32, 48, 64, 128, 256, 512)


def _rounded(x, y, left, top, right, bottom, radius):
    if not (left <= x <= right and top <= y <= bottom):
        return False
    near_x = min(max(x, left + radius), right - radius)
    near_y = min(max(y, top + radius), bottom - radius)
    return (x - near_x) ** 2 + (y - near_y) ** 2 <= radius ** 2


def _colour(x, y):
    """Colour at a point of the unit square: three server rows, the last one blocked."""
    if not _rounded(x, y, 0.03, 0.03, 0.97, 0.97, 0.22):
        return None
    for index, top in enumerate((0.22, 0.43, 0.64)):
        if _rounded(x, y, 0.20, top, 0.80, top + 0.14, 0.07):
            light = (x - 0.28) ** 2 + (y - top - 0.07) ** 2 <= 0.033 ** 2
            if light:
                return TILE
            return BLOCKED if index == 2 else BAR
    return TILE


def png(size):
    raw = bytearray()
    for row in range(size):
        raw.append(0)
        for column in range(size):
            hits = []
            for sy in range(SAMPLES):
                for sx in range(SAMPLES):
                    hit = _colour((column + (sx + 0.5) / SAMPLES) / size,
                                  (row + (sy + 0.5) / SAMPLES) / size)
                    if hit:
                        hits.append(hit)
            if hits:
                raw.extend(round(sum(c[i] for c in hits) / len(hits)) for i in range(3))
            else:
                raw.extend((0, 0, 0))
            raw.append(round(255 * len(hits) / SAMPLES ** 2))

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def ico(images):
    offset = 6 + 16 * len(images)
    directory, payload = bytearray(struct.pack("<HHH", 0, 1, len(images))), bytearray()
    for size, data in images:
        side = 0 if size >= 256 else size
        directory += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(data), offset)
        payload += data
        offset += len(data)
    return bytes(directory + payload)


def icns(images):
    kinds = {128: b"ic07", 256: b"ic08", 512: b"ic09"}
    body = b"".join(
        kinds[size] + struct.pack(">I", len(data) + 8) + data for size, data in images)
    return b"icns" + struct.pack(">I", len(body) + 8) + body


def build(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    images = {size: png(size) for size in PNG_SIZES}
    for size, data in images.items():
        (out / f"hosts-manager-{size}.png").write_bytes(data)
    (out / "hosts-manager.ico").write_bytes(ico([(s, images[s]) for s in (16, 32, 48, 256)]))
    (out / "hosts-manager.icns").write_bytes(icns([(s, images[s]) for s in (128, 256, 512)]))


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parent / "icons")
