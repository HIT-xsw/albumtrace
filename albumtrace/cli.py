"""Command-line and embeddable entry point. This module never changes cwd."""

import argparse
import csv
import os
from pathlib import Path
import sys

from .audit import audit
from .demo import create_sample
from .report import write_report


def _path(raw):
    if not raw.strip():
        raise ValueError("路径不能为空")
    path = Path(raw).expanduser().resolve()
    if os.name == "nt":
        name = str(path)
        if name.startswith("\\\\.\\"):
            raise ValueError("不支持设备路径")
        if not name.startswith("\\\\?\\"):
            name = ("\\\\?\\UNC\\" + name[2:] if name.startswith("\\\\")
                    else "\\\\?\\" + name)
            path = Path(name)
    return path


def _inputs(args, output):
    sources = [_path(path) for path in args.source]
    target = _path(args.target)
    roots = [*sources, target]
    for index, root in enumerate(roots):
        if not root.is_dir():
            raise ValueError(f"目录不存在或不可访问，{root}")
        for other in [*roots[index + 1:], output]:
            if root.is_relative_to(other) or other.is_relative_to(root):
                raise ValueError(f"输入与输出目录不可重复或嵌套，{root} 与 {other}")
    manifest = _path(args.manifest) if args.manifest is not None else None
    if manifest and not manifest.is_file():
        raise ValueError(f"日期清单不存在或不可访问，{manifest}")
    return sources, target, manifest


def _parser():
    parser = argparse.ArgumentParser(prog="albumtrace", description="相册迁移只读核对")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="核对本地原件与目标导出")
    run.add_argument("--source", action="append", required=True, help="原件批次目录，可重复")
    run.add_argument("--target", required=True, help="目标相册导出目录")
    run.add_argument("--manifest", help="目标相册日期 CSV，列为 path,taken_at")
    demo = commands.add_parser("demo", help="生成合成样本并核对")
    for command in (run, demo):
        command.add_argument("-o", "--output", required=True, help="全新输出目录")
    return parser


def _message(stream, text):
    if stream is None:
        return
    try:
        print(text, file=stream)
    except UnicodeEncodeError:
        print(text.encode("ascii", "backslashreplace").decode(), file=stream)


def main(argv: list[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
        output = _path(args.output)
        if os.path.lexists(args.output) or os.path.lexists(output):
            raise ValueError(f"输出路径已存在，请指定全新目录，{args.output}")
        if args.command == "demo":
            output.mkdir(parents=True, exist_ok=False)
            inputs = create_sample(output / "sample")
            report = audit(*inputs)
        else:
            inputs = _inputs(args, output)
            report = audit(*inputs)
            output.mkdir(parents=True, exist_ok=False)
        write_report(output, report)
    except SystemExit as exc:
        return int(exc.code or 0)
    except (OSError, RuntimeError, ValueError, csv.Error) as exc:
        _message(sys.stderr, f"AlbumTrace 未完成，{exc}")
        return 2
    counts = report["summary"]
    _message(sys.stdout, f"已写入 {Path(args.output) / 'report.html'}\n"
             f"内容匹配 {counts['matched']} 份，缺少 {counts['missing']} 份，"
             f"多出 {counts['extra']} 份，日期不符 {counts['date_mismatch']} 份，"
             f"日期待核 {counts['date_unknown']} 份，异常 {counts['issues']} 条。")
    return 0
