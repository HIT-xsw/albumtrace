"""Count occurrences per byte fingerprint and compare attributable capture times."""

from collections import Counter, defaultdict, deque

from .scan import apply_manifest, scan


def _groups(items):
    groups = defaultdict(list)
    for item in items:
        groups[item.key].append(item)
    return groups


def _pairs(originals, copies):
    """Prefer an exact relative path *within* a hash group, then stable order."""
    available = {copy.path: copy for copy in copies}
    paired, waiting = [], []
    for item in originals:
        if item.path in available:
            paired.append((item, available.pop(item.path)))
        else:
            waiting.append(item)
    rest = deque(available.values())
    for item in waiting:
        paired.append((item, rest.popleft() if rest else None))
    for copy in rest:
        paired.append((None, copy))
    return paired


def _compare(source, target, ambiguous, same_name_dates):
    if ambiguous:
        return "unknown", "同内容多份副本的时间来源不唯一，需按组核实", ""
    left, right = source.stamp, target.stamp
    if not (left.utc and right.utc):
        notes = [prefix + stamp.note for prefix, stamp in (("原件", left), ("目标", right))
                 if stamp.note]
        return "unknown", "；".join(notes), ""
    if left.utc == right.utc:
        return "equal", "换算至 UTC 后为同一时刻", ""
    if left.utc[:19] == right.utc[:19]:
        return "unknown", "仅秒以下精度有差异，原件时间精度不足", ""
    hints = same_name_dates.get((source.name, right.utc))
    if hints:
        hint = hints[0]
        other = f"{hint.batch} / {hint.path}"
        if len(hints) > 1:
            other += f" 等 {len(hints)} 份记录"
        return "suspected_swap", "目标日期与另一同名异物的日期相同，疑似串用，也可能有人工改期", other
    return "mismatch", "拍摄时刻不一致，需核实人工改期或导入设置", ""


def reconcile(sources, targets):
    src, dst = _groups(sources), _groups(targets)
    name_keys = defaultdict(set)
    dates, candidates = defaultdict(list), defaultdict(list)
    uncertain = {key for key, group in src.items()
                 if len({item.stamp.utc for item in group}) > 1}
    for item in sources:
        name_keys[item.name].add(item.key)
        if item.stamp.utc and item.key not in uncertain:
            dates[item.name, item.stamp.utc].append(item)
    for item in targets:
        name_keys[item.name].add(item.key)
        if item.key not in src:
            candidates[item.name.rsplit(".", 1)[0]].append(item.path)

    rows = []
    for key in dict.fromkeys([*src, *dst]):
        originals, copies = src.get(key, []), dst.get(key, [])
        a, b = len(originals), len(copies)
        ambiguous = key in uncertain or (
            b > a and len({copy.stamp.utc for copy in copies}) > 1
        )
        for index, (left, right) in enumerate(_pairs(originals, copies)):
            status, date_status, candidate, notes = "matched", "na", "", []
            renamed = False
            if left and right:
                renamed = left.path.rsplit("/", 1)[-1] != right.path.rsplit("/", 1)[-1]
                date_status, comment, candidate = _compare(left, right, ambiguous, dates)
                notes.append(comment)
            elif left:
                status = "missing"
                notes.append("目标缺少该内容的等字节副本")
                related = candidates.get(left.name.rsplit(".", 1)[0])
                if related:
                    status = "transcode_review"
                    candidate = " | ".join(related[:3])
                    if len(related) > 3:
                        candidate += f" 等 {len(related)} 份"
                    notes.append("另有同主文件名的不同内容，可能转码、编辑或碰名，未配对")
            elif a or index > 0:
                status = "duplicate_extra"
                notes.append("目标同内容副本多出一份")
            else:
                status = "extra"
                notes.append("目标独有内容，需确认来源")
            if max(a, b) > 1:
                notes.append(f"此内容原件 {a} 份，目标 {b} 份，仅按份数配对，副本归属待核")
            collision = any(len(name_keys[i.name]) > 1 for i in (left, right) if i)
            if collision:
                notes.append("存在同名不同内容")
            rows.append({
                "status": status,
                "batch": left.batch if left else "",
                "source_path": left.path if left else "",
                "target_path": right.path if right else "",
                "size": key[0],
                "sha256": key[1],
                "source_copies": a,
                "target_copies": b,
                "renamed": renamed,
                "name_collision": collision,
                "date_status": date_status,
                "source_metadata": left.stamp.origin if left else "",
                "source_date": left.stamp.raw if left else "",
                "source_utc": left.stamp.utc if left else "",
                "target_metadata": right.stamp.origin if right else "",
                "target_date": right.stamp.raw if right else "",
                "target_utc": right.stamp.utc if right else "",
                "candidate": candidate,
                "reason": "。".join(notes),
            })
    return rows


def audit(sources, target, manifest):
    issues, originals, batches = [], [], {}
    for i, root in enumerate(sources, start=1):
        batch = f"S{i:02d}"
        batches[batch] = str(root)
        group = scan(root, batch, issues)
        if not group:
            issues.append({"batch": batch, "path": ".", "detail": "未读到支持的媒体文件"})
        originals.extend(group)
    targets = scan(target, "目标", issues, target=True)
    if not targets:
        issues.append({"batch": "目标", "path": ".", "detail": "未读到支持的媒体文件"})
    if manifest:
        apply_manifest(manifest, targets, issues)
    rows = reconcile(originals, targets)
    states = Counter(row["status"] for row in rows)
    dates = Counter(row["date_status"] for row in rows)
    summary = {
        "source_files": len(originals),
        "target_files": len(targets),
        "matched": states["matched"],
        "missing": states["missing"] + states["transcode_review"],
        "extra": states["extra"] + states["duplicate_extra"],
        "renamed": sum(row["renamed"] for row in rows),
        "duplicate_extra": states["duplicate_extra"],
        "transcode_review": states["transcode_review"],
        "source_duplicate_copies": len(originals) - len({item.key for item in originals}),
        "target_duplicate_copies": len(targets) - len({item.key for item in targets}),
        "name_collision_rows": sum(row["name_collision"] for row in rows),
        "date_equal": dates["equal"],
        "date_mismatch": dates["mismatch"] + dates["suspected_swap"],
        "date_swap_suspected": dates["suspected_swap"],
        "date_unknown": dates["unknown"],
        "issues": len(issues),
    }
    return {"summary": summary, "sources": batches, "target": str(target),
            "manifest": str(manifest) if manifest else None, "rows": rows,
            "issues": sorted(issues, key=lambda e: (e["batch"], e["path"], e["detail"]))}
