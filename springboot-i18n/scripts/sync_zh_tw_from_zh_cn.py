#!/usr/bin/env python3
"""从后端 zh_CN 语言包批量派生 zh_TW。"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import List

try:
    from opencc import OpenCC
except ImportError:  # pragma: no cover - 运行环境缺依赖时直接报错退出
    OpenCC = None


SOURCE_SUFFIX_RE = re.compile(r"_(?P<locale>[A-Za-z]{2,3}(?:_[A-Za-z]{2,3})?)\.properties$")
I18N_DIR_MARKER = ("src", "main", "resources", "i18n")


@dataclass
class SyncReport:
    source_locale: str
    target_locale: str
    files_written: List[str]
    stale_target_files: List[str]
    stale_target_files_deleted: List[str]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate backend zh_TW locale bundles from zh_CN with OpenCC."
    )
    parser.add_argument(
        "--root",
        default="mapgis-boot",
        help="Project root to scan (default: auto-locate mapgis-boot from script location or use this value).",
    )
    parser.add_argument(
        "--source-locale",
        default="zh_CN",
        help="Source locale suffix (default: zh_CN).",
    )
    parser.add_argument(
        "--target-locale",
        default="zh_TW",
        help="Target locale suffix (default: zh_TW).",
    )
    parser.add_argument(
        "--delete-stale-targets",
        action="store_true",
        help="Delete target locale files that no longer have a matching source locale file.",
    )
    parser.add_argument(
        "--json-output",
        default="",
        help="Optional path to save JSON report.",
    )
    return parser.parse_args()


def build_converter() -> OpenCC:
    if OpenCC is None:
        raise RuntimeError(
            "Missing dependency 'opencc'. Use `uv run --with opencc-python-reimplemented python scripts/sync_zh_tw_from_zh_cn.py ...`"
        )
    return OpenCC("s2twp")


def locate_default_root() -> Path | None:
    start = Path(__file__).resolve().parent
    for parent in [start] + list(start.parents):
        candidate = parent / "mapgis-boot"
        if candidate.exists() and candidate.is_dir():
            return candidate.resolve()
    for parent in [start] + list(start.parents):
        if (parent / ".git").exists():
            candidate = parent / "mapgis-boot"
            if candidate.exists() and candidate.is_dir():
                return candidate.resolve()
    return None


def resolve_root(root_arg: str) -> Path:
    if root_arg == "mapgis-boot":
        auto = locate_default_root()
        if auto is None:
            raise FileNotFoundError("Could not auto-locate 'mapgis-boot' from script location.")
        return auto
    root = Path(root_arg).resolve()
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Invalid root directory: {root}")
    return root


def is_i18n_properties_file(path: Path) -> bool:
    parts = path.parts
    if len(parts) < len(I18N_DIR_MARKER) + 1:
        return False
    for index in range(len(parts) - len(I18N_DIR_MARKER) + 1):
        if tuple(parts[index : index + len(I18N_DIR_MARKER)]) == I18N_DIR_MARKER:
            return True
    return False


def collect_locale_files(root: Path, locale: str) -> List[Path]:
    matches: List[Path] = []
    suffix = f"_{locale}.properties"
    for path in root.rglob(f"*{suffix}"):
        if path.is_file() and is_i18n_properties_file(path):
            matches.append(path)
    matches.sort()
    return matches


def replace_locale_suffix(file_name: str, source_locale: str, target_locale: str) -> str:
    source_suffix = f"_{source_locale}.properties"
    target_suffix = f"_{target_locale}.properties"
    if not file_name.endswith(source_suffix):
        raise ValueError(f"Source file does not end with {source_suffix}: {file_name}")
    return file_name[: -len(source_suffix)] + target_suffix


def rel(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root)).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")


def sync_locale_files(
    root: Path,
    source_locale: str,
    target_locale: str,
    delete_stale_targets: bool,
    converter: OpenCC,
) -> SyncReport:
    source_files = collect_locale_files(root, source_locale)
    if not source_files:
        raise FileNotFoundError(f"No source locale files found for {source_locale} under: {root}")

    files_written: List[str] = []
    expected_targets: set[Path] = set()
    for source_file in source_files:
        target_file = source_file.with_name(replace_locale_suffix(source_file.name, source_locale, target_locale))
        expected_targets.add(target_file.resolve())
        converted = converter.convert(source_file.read_text(encoding="utf-8", errors="ignore"))
        target_file.write_text(converted, encoding="utf-8")
        files_written.append(rel(target_file, root))

    stale_target_files: List[str] = []
    stale_target_files_deleted: List[str] = []
    for target_file in collect_locale_files(root, target_locale):
        resolved_target = target_file.resolve()
        if resolved_target in expected_targets:
            continue
        stale_target_files.append(rel(target_file, root))
        if delete_stale_targets:
            target_file.unlink()
            stale_target_files_deleted.append(rel(target_file, root))

    return SyncReport(
        source_locale=source_locale,
        target_locale=target_locale,
        files_written=files_written,
        stale_target_files=stale_target_files,
        stale_target_files_deleted=stale_target_files_deleted,
    )


def main() -> int:
    args = parse_args()

    try:
        root = resolve_root(args.root)
    except FileNotFoundError as exc:
        print(f"[ERROR] {exc}")
        return 2

    try:
        converter = build_converter()
    except RuntimeError as exc:
        print(f"[ERROR] {exc}")
        return 2

    try:
        report = sync_locale_files(
            root=root,
            source_locale=args.source_locale,
            target_locale=args.target_locale,
            delete_stale_targets=args.delete_stale_targets,
            converter=converter,
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"[ERROR] {exc}")
        return 2

    print(f"ROOT={root.as_posix()}")
    print(f"SOURCE_LOCALE={report.source_locale}")
    print(f"TARGET_LOCALE={report.target_locale}")
    print(f"FILES_WRITTEN={len(report.files_written)}")
    print(f"STALE_TARGET_FILES={len(report.stale_target_files)}")
    print(f"STALE_TARGET_FILES_DELETED={len(report.stale_target_files_deleted)}")
    if report.stale_target_files:
        print("--STALE_TARGET_FILES_TOP20--")
        for item in report.stale_target_files[:20]:
            print(item)

    if args.json_output:
        output_path = Path(args.json_output)
        if not output_path.is_absolute():
            output_path = root.parent / output_path
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(asdict(report), ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"JSON_REPORT={output_path.as_posix()}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
