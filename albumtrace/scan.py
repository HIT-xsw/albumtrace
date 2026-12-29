"""Read-only inventories and conservative timestamp attribution."""

import csv
import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path, PureWindowsPath

MEDIA = frozenset("""
.jpg .jpeg .jpe .jfif .png .gif .webp .heic .heif .hif .avif .tif .tiff .bmp .dng
.raw .arw .cr2 .cr3 .nef .raf .orf .rw2 .pef .srw .mp4 .m4v .mov .avi .mkv .3gp
.3g2 .webm .mpg .mpeg .mts .m2ts .wmv .flv .vob .mxf .mpo .jxl
""".split())
BLOCK = 1024 * 1024
MAX_JSON = 4 * BLOCK


@dataclass(frozen=True, slots=True)
class Stamp:
    origin: str = ""
    raw: str = ""
    utc: str = ""
    note: str = "未提供拍摄时间"


@dataclass(slots=True)
class Media:
    batch: str
    path: str
    size: int
    sha256: str
    stamp: Stamp

    @property
    def key(self):
        return self.size, self.sha256

    @property
    def name(self):
        return self.path.rsplit("/", 1)[-1].casefold()


def issue(issues, batch, path, detail):
    issues.append({"batch": batch, "path": path, "detail": detail})


def read_stamp(origin, value, *, takeout=False):
    """Accept Unix seconds or a full ISO date-time. Never infer the machine's zone."""
    raw = str(value).strip() if type(value) in (str, int) else ""
    if not raw:
        return Stamp(origin, note="缺少拍摄时间")
    try:
        if re.fullmatch(r"-?[0-9]{1,12}", raw):
            moment = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(seconds=int(raw))
        elif takeout:
            raise ValueError
        else:
            match = re.fullmatch(
                r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}"
                r"(?::[0-9]{2}(?:\.[0-9]{1,6})?)?"
                r"(Z|[+-](?:[01][0-9]|2[0-3]):?[0-5][0-9])?", raw
            )
            if not match:
                raise ValueError
            moment = datetime.fromisoformat(raw)
            if moment.tzinfo is None or match[1] in ("-00:00", "-0000"):
                return Stamp(origin, raw, note="时区不明，未比较日期")
        normalized = moment.astimezone(UTC).isoformat().replace("+00:00", "Z")
        return Stamp(origin, raw, normalized, "")
    except (ValueError, OverflowError):
        return Stamp(origin, raw, note="时间格式或范围无效")


def _unique_object(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError("JSON 含重复字段")
        data[key] = value
    return data


def _metadata(media, relative, batch, sidecars, issues):
    wanted = (media.name + ".json", media.name + ".supplemental-metadata.json")
    files = [sidecars[name] for name in wanted if name in sidecars]
    if not files:
        return Stamp(note="未找到同目录的 Takeout JSON")
    origins = [(relative.parent / item.name).as_posix() for item in files]
    if len(files) != 1:
        issue(issues, batch, relative.as_posix(), "多份 JSON，无法确定日期来源")
        return Stamp(" | ".join(origins), note="多份 JSON 待核")
    origin = origins[0]
    try:
        with files[0].open("rb") as stream:
            blob = stream.read(MAX_JSON + 1)
        if len(blob) > MAX_JSON:
            raise ValueError("JSON 超过 4 MiB")
        data = json.loads(blob.decode("utf-8-sig"), object_pairs_hook=_unique_object)
        if not isinstance(data, dict):
            raise ValueError("JSON 顶层须为对象")
        if data.get("title", media.name) != media.name:
            raise ValueError("JSON 的 title 与原件文件名不一致")
        taken = data.get("photoTakenTime")
        value = taken.get("timestamp") if isinstance(taken, dict) else None
        stamp = read_stamp(origin, value, takeout=True)
        if stamp.note:
            issue(issues, batch, origin, "photoTakenTime.timestamp " + stamp.note)
        return stamp
    except (OSError, ValueError, RecursionError) as exc:
        issue(issues, batch, origin, f"元数据无法核实，{exc}")
        return Stamp(origin, note="JSON 待核")


def _identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _fingerprint(path, initial):
    digest = hashlib.sha256()
    count = 0
    with path.open("rb") as stream:
        while chunk := stream.read(BLOCK):
            digest.update(chunk)
            count += len(chunk)
        end = os.fstat(stream.fileno())
    if count != initial.st_size or not (
        _identity(initial) == _identity(end) == _identity(path.lstat())
    ):
        raise OSError("文件在扫描中发生变化")
    return digest.hexdigest()


def scan(root: Path, batch: str, issues, *, target=False):
    """Iterative walk, one media stream at a time. Exclude all reparse points."""
    files = []
    pending = [root]
    while pending:
        folder = pending.pop()
        media, sidecars = [], {}
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    path = Path(entry.path)
                    relative = path.relative_to(root).as_posix()
                    try:
                        # Windows DirEntry.stat() may report a zero file identifier.
                        info = path.lstat()
                    except OSError as exc:
                        issue(issues, batch, relative, f"属性读取失败，{exc}")
                        continue
                    if stat.S_ISLNK(info.st_mode) or (
                        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    ):
                        issue(issues, batch, relative, "已跳过链接或重解析点")
                    elif stat.S_ISDIR(info.st_mode):
                        pending.append(path)
                    elif not stat.S_ISREG(info.st_mode):
                        issue(issues, batch, relative, "跳过非常规文件")
                    elif path.suffix.casefold() in MEDIA:
                        media.append((path, info))
                    elif not target and path.suffix.casefold() == ".json":
                        sidecars[path.name] = path
        except OSError as exc:
            issue(issues, batch, folder.relative_to(root).as_posix(), f"目录读取失败，{exc}")
        for path, info in media:
            relative = path.relative_to(root)
            try:
                if not info.st_size:
                    raise OSError("零字节媒体文件")
                sha = _fingerprint(path, info)
            except OSError as exc:
                issue(issues, batch, relative.as_posix(), f"原始字节读取失败，{exc}")
                continue
            stamp = (Stamp(note="未提供目标相册日期清单") if target else
                     _metadata(path, relative, batch, sidecars, issues))
            files.append(Media(batch, relative.as_posix(), info.st_size, sha, stamp))
    files.sort(key=lambda item: item.path)
    return files


def apply_manifest(path: Path, targets, issues):
    """Join on the target-relative path only, never on basename or source path."""
    by_path = {item.path: item for item in targets}
    for item in targets:
        item.stamp = Stamp(note="日期清单未列此目标路径")
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        rows = csv.reader(stream, strict=True)
        headers = next(rows, [])
        if headers.count("path") != 1 or headers.count("taken_at") != 1:
            raise ValueError("日期清单必须包含唯一的 path、taken_at 列")
        path_idx, date_idx = headers.index("path"), headers.index("taken_at")
        for row in rows:
            if not row:
                continue
            origin = f"CSV 第 {rows.line_num} 行"
            if len(row) != len(headers):
                raise ValueError(f"{origin}字段数量与表头不一致")
            name = row[path_idx].replace("\\", "/")
            if (PureWindowsPath(name).drive or "\0" in name
                    or any(part in ("", ".", "..") for part in name.split("/"))):
                issue(issues, "CSV", name, f"{origin}需要目标目录内的相对路径")
                continue
            item = by_path.get(name)
            if item is None:
                issue(issues, "CSV", name, f"{origin}未匹配到可读目标文件")
            elif item.stamp.origin:
                issue(issues, "CSV", name, f"{origin}路径重复，已停用此路径的日期比较")
                item.stamp = Stamp(item.stamp.origin, note="清单中该路径重复")
            else:
                item.stamp = read_stamp(origin, row[date_idx])
                if item.stamp.note:
                    issue(issues, "CSV", name, f"{origin}{item.stamp.note}")
