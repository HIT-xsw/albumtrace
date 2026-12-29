"""Generate tiny, valid single-color images and invented metadata, all locally."""

import csv
import json
import struct
import zlib
from datetime import UTC, datetime


def _png(rgb):
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data)))

    header = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(b"\0" + rgb)) + chunk(b"IEND", b""))


def _bmp(rgb):
    return (struct.pack("<2sIHHI", b"BM", 58, 0, 0, 54)
            + struct.pack("<IiiHHIIiiII", 40, 1, 1, 1, 24, 0, 4, 0, 0, 0, 0)
            + rgb[::-1] + b"\0")


def create_sample(root):
    a, b = root / "source-a", root / "source-b"
    target, manifest = root / "target", root / "manifest.csv"
    may, august = "2024-05-01T00:00:00Z", "2024-08-07T00:00:00Z"
    dates = [("path", "taken_at")]

    def save(path, blob):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(blob)

    def original(batch, name, color, date=may, suffix=".json"):
        path = batch / name
        data = _png(bytes.fromhex(color))
        stamp = int(datetime.fromisoformat(date).astimezone(UTC).timestamp())
        metadata = {"title": path.name, "photoTakenTime": {"timestamp": str(stamp)}}
        save(path, data)
        save(path.with_name(path.name + suffix), json.dumps(metadata).encode("utf-8"))
        return data

    def exported(name, content, date=may):
        save(target / name, content)
        dates.append((name, date))

    spring = original(a, "旅行/IMG_1.png", "358e75")
    autumn = original(b, "旅行/IMG_1.png", "e1924b", august, ".supplemental-metadata.json")
    exported("春/IMG_1.png", spring, august)
    exported("秋/IMG_1.png", autumn, "2024-08-07T08:00:00+08:00")
    exported("新名字.png", original(a, "夜景.png", "293767"), "2024-04-30T19:00:00-05:00")
    original(a, "小桥.png", "887744")
    lake = original(b, "湖边.png", "1177bb")
    exported("湖边.png", lake)
    exported("重复/湖边.png", lake)
    original(b, "车站.png", "d43855")
    exported("车站.bmp", _bmp(bytes.fromhex("d43855")))
    exported("时区.png", original(b, "时区.png", "a862b0"), "2024-05-01 08:00:00")
    with manifest.open("x", encoding="utf-8-sig", newline="") as stream:
        csv.writer(stream).writerows(dates)
    return [a, b], target, manifest
