"""Cut the state and province outlines out of Fieldmark's desktop/geo.bin.

    python tools/build_outlines.py path/to/fieldmark/desktop/geo.bin

Writes roost/data/outlines.bin: the same "FMG2" format, without the counties. Boundaries are
public domain (US Census, Natural Earth).
"""
import struct
import sys
from pathlib import Path


def varint(b, i):
    n = shift = 0
    while True:
        c = b[i]
        i += 1
        n |= (c & 127) << shift
        if c < 128:
            return n, i
        shift += 7


def main():
    b = Path(sys.argv[1]).read_bytes()
    assert b[:4] == b"FMG2"
    count = struct.unpack(">H", b[8:10])[0]
    i, keep, seen = 10, [], []
    for _ in range(count):
        start = i
        kind, code, n = struct.unpack(">B2sB", b[i:i + 4])
        i += 4 + n
        rings = struct.unpack(">iiiiH", b[i:i + 18])[4]
        i += 18
        for _ in range(rings):
            pts, i = varint(b, i)
            for _ in range(pts * 2):
                _, i = varint(b, i)
        if kind in (1, 2):
            keep.append(b[start:i])
            seen.append(code.decode())
    assert i == len(b), (i, len(b))
    out = Path(__file__).resolve().parent.parent / "roost" / "data" / "outlines.bin"
    out.write_bytes(b[:8] + struct.pack(">H", len(keep)) + b"".join(keep))
    print(len(keep), "regions,", out.stat().st_size // 1024, "KB:", " ".join(sorted(seen)))


main()
