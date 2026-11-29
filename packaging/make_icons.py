"""Assemble the installer icons from the logo in packaging/icons, with the standard library only."""
import struct
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parent / "icons"
PNG_SIZES = (16, 32, 48, 64, 128, 256, 512)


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
    images = {size: (SOURCE / f"hosts-manager-{size}.png").read_bytes() for size in PNG_SIZES}
    for size, data in images.items():
        (out / f"hosts-manager-{size}.png").write_bytes(data)
    (out / "hosts-manager.ico").write_bytes(ico([(s, images[s]) for s in (16, 32, 48, 256)]))
    (out / "hosts-manager.icns").write_bytes(icns([(s, images[s]) for s in (128, 256, 512)]))


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else SOURCE.parent.parent / "build" / "icons")
