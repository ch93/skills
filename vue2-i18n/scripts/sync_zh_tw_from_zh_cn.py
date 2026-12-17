#!/usr/bin/env python3
"""使用 OpenCC 从 zh-CN 批量生成 zh-TW 语言包。"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import List

try:
    from opencc import OpenCC
except ImportError:  # pragma: no cover - 运行环境缺依赖时直接报错退出
    OpenCC = None


@dataclass
class ProjectSyncReport:
    project: str
    source_lang: str
    target_lang: str
    files_written: List[str]
    entry_written: str
    stale_target_files: List[str]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate zh-TW locale bundles from zh-CN with OpenCC")
    parser.add_argument(
        "--workspace-root",
        default=".",
        help="Workspace root path (default: current directory)",
    )
    parser.add_argument(
        "--projects",
        nargs="+",
        default=["mapgis-manager", "mapgis-portal"],
        help="Project folders to process",
    )
    parser.add_argument(
        "--source-lang",
        default="zh-CN",
        help="Source locale directory name",
    )
    parser.add_argument(
        "--target-lang",
        default="zh-TW",
        help="Target locale directory name.",
    )
    parser.add_argument(
        "--json-output",
        default="",
        help="Optional path to save JSON report",
    )
    return parser.parse_args()


def build_converter() -> OpenCC:
    if OpenCC is None:
        raise RuntimeError(
            "Missing dependency 'opencc'. Use `uv run --with opencc-python-reimplemented python scripts/sync_zh_tw_from_zh_cn.py ...`"
        )
    return OpenCC("s2twp")


def rewrite_entry_text(text: str, source_lang: str, target_lang: str) -> str:
    source_ant = source_lang.replace("-", "_")
    target_ant = target_lang.replace("-", "_")
    source_moment = source_lang.lower()
    target_moment = target_lang.lower()
    rewritten = text.replace(f"/{source_ant}'", f"/{target_ant}'")
    rewritten = rewritten.replace(f'/{source_ant}"', f'/{target_ant}"')
    rewritten = rewritten.replace(f"/{source_moment}'", f"/{target_moment}'")
    rewritten = rewritten.replace(f'/{source_moment}"', f'/{target_moment}"')
    rewritten = rewritten.replace(f"./{source_lang}/", f"./{target_lang}/")
    rewritten = rewritten.replace(f"./{source_lang}'", f"./{target_lang}'")
    rewritten = rewritten.replace(f'./{source_lang}"', f'./{target_lang}"')
    rewritten = rewritten.replace(f"'{source_moment}'", f"'{target_moment}'")
    rewritten = rewritten.replace(f'"{source_moment}"', f'"{target_moment}"')
    return rewritten


def sync_project(project_root: Path, source_lang: str, target_lang: str, converter: OpenCC) -> ProjectSyncReport:
    lang_root = project_root / "src" / "locales" / "lang"
    source_dir = lang_root / source_lang
    target_dir = lang_root / target_lang
    if not source_dir.exists():
        raise FileNotFoundError(f"Source locale directory not found: {source_dir}")

    files_written: List[str] = []
    source_rel_paths = {
        str(source_file.relative_to(source_dir)).replace("\\", "/") for source_file in source_dir.rglob("*.js")
    }

    for source_file in sorted(source_dir.rglob("*.js")):
        rel_path = source_file.relative_to(source_dir)
        target_file = target_dir / rel_path
        converted = converter.convert(source_file.read_text(encoding="utf-8", errors="ignore"))
        target_file.parent.mkdir(parents=True, exist_ok=True)
        target_file.write_text(converted, encoding="utf-8")
        files_written.append(str(target_file.relative_to(project_root)).replace("\\", "/"))

    stale_target_files: List[str] = []
    if target_dir.exists():
        for target_file in sorted(target_dir.rglob("*.js")):
            rel_path = str(target_file.relative_to(target_dir)).replace("\\", "/")
            if rel_path not in source_rel_paths:
                stale_target_files.append(str(target_file.relative_to(project_root)).replace("\\", "/"))

    entry_written = ""
    source_entry = lang_root / f"{source_lang}.js"
    if source_entry.exists():
        target_entry = lang_root / f"{target_lang}.js"
        entry_text = rewrite_entry_text(source_entry.read_text(encoding="utf-8", errors="ignore"), source_lang, target_lang)
        target_entry.write_text(entry_text, encoding="utf-8")
        entry_written = str(target_entry.relative_to(project_root)).replace("\\", "/")

    return ProjectSyncReport(
        project=project_root.name,
        source_lang=source_lang,
        target_lang=target_lang,
        files_written=files_written,
        entry_written=entry_written,
        stale_target_files=stale_target_files,
    )


def main() -> int:
    args = parse_args()
    root = Path(args.workspace_root).resolve()

    try:
        converter = build_converter()
    except RuntimeError as exc:
        print(f"[ERROR] {exc}")
        return 2

    results: List[ProjectSyncReport] = []
    failed = False
    for project_name in args.projects:
        project_root = root / project_name
        if not project_root.exists():
            print(f"[ERROR] Project not found: {project_root}")
            failed = True
            continue
        try:
            report = sync_project(project_root, args.source_lang, args.target_lang, converter)
        except FileNotFoundError as exc:
            print(f"[ERROR] {exc}")
            failed = True
            continue
        results.append(report)

        print(f"PROJECT={report.project}")
        print(f"FILES_WRITTEN={len(report.files_written)}")
        print(f"ENTRY_WRITTEN={1 if report.entry_written else 0}")
        print(f"STALE_TARGET_FILES={len(report.stale_target_files)}")
        if report.entry_written:
            print(f"ENTRY_FILE={report.entry_written}")
        if report.stale_target_files:
            print("--STALE_TARGET_FILES_TOP20--")
            for item in report.stale_target_files[:20]:
                print(item)
        print("====")

    if args.json_output:
        output_path = Path(args.json_output)
        if not output_path.is_absolute():
            output_path = root / output_path
        payload = [asdict(item) for item in results]
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"JSON_REPORT={output_path.as_posix()}")

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
