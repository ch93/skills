#!/usr/bin/env python3
"""Vue2 i18n audit checker for multi-project workspaces.

Checks:
1) Locale file completeness.
2) Locale key consistency.
3) Code i18n key existence in locale bundles.
4) Unused key statistics with dynamic-prefix protection.
5) Locale file structure validation.
6) Key quality validation.

Default languages: zh-CN, en-US, zh-TW.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from http import HTTPStatus
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
from typing import Dict, List, Set, Tuple

DEFAULT_SCAN_EXTENSIONS = {".vue", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}
BINARY_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".bmp",
    ".ico",
    ".svg",
    ".mp3",
    ".mp4",
    ".wav",
    ".ogg",
    ".pdf",
    ".zip",
    ".rar",
    ".7z",
    ".tar",
    ".gz",
    ".jar",
    ".woff",
    ".woff2",
    ".ttf",
    ".eot",
    ".otf",
    ".exe",
    ".dll",
    ".so",
    ".class",
    ".pyc",
}
IGNORE_FILES_FOR_UNUSED = ("menu.js", "enums.js", "enum.js", "router.js")
IGNORE_UNUSED_KEY_PREFIXES = ("components.request.code.",)
ALLOWED_META_KEYS = {"antLocale", "momentName", "momentLocale", "message"}
SHARED_BUNDLE_FILES = {"global.js", "components.js"}
KEY_SEGMENT_PATTERN = re.compile(r"^[a-z][A-Za-z0-9]*$")
PURE_DIGIT_SEGMENT_PATTERN = re.compile(r"^\d+$")
GENERIC_DIGIT_SEGMENT_PATTERN = re.compile(
    r"^(?:key|item|value|field|data|temp|test|row|col|tab|step|node|group|module|type|msg|tip|text)\d+$",
    re.IGNORECASE,
)
STATIC_KEY_PATTERNS = [
    re.compile(r"\$t\(\s*'([^']+)'"),
    re.compile(r'\$t\(\s*"([^\"]+)"'),
    re.compile(r"\$tc\(\s*'([^']+)'"),
    re.compile(r'\$tc\(\s*"([^\"]+)"'),
    re.compile(r"i18n\.t\(\s*'([^']+)'"),
    re.compile(r'i18n\.t\(\s*"([^\"]+)"'),
    re.compile(r"i18nRender\(\s*'([^']+)'"),
    re.compile(r'i18nRender\(\s*"([^\"]+)"'),
]
DYNAMIC_PREFIX_PATTERNS = [
    re.compile(r"\$t\(\s*'([^']+\.?)'\s*\+"),
    re.compile(r'\$t\(\s*"([^\"]+\.?)"\s*\+'),
    re.compile(r"\$tc\(\s*'([^']+\.?)'\s*\+"),
    re.compile(r'\$tc\(\s*"([^\"]+\.?)"\s*\+'),
    re.compile(r"i18n\.t\(\s*'([^']+\.?)'\s*\+"),
    re.compile(r'i18n\.t\(\s*"([^\"]+\.?)"\s*\+'),
    re.compile(r"i18nRender\(\s*'([^']+\.?)'\s*\+"),
    re.compile(r'i18nRender\(\s*"([^\"]+\.?)"\s*\+'),
]
SPECIAL_ALLOWED_KEY_PATTERNS = [
    re.compile(r"^exception\.[1-5]\d{2}$"),
]
HTTP_STATUS_CODES = {status.value for status in HTTPStatus}
REQUEST_CODE_KEY_PATTERN = re.compile(r"^components\.request\.code\.(\d{3})$")


@dataclass
class Mismatch:
    file: str
    lang: str
    missing: List[str]
    extra: List[str]


@dataclass
class StructureViolation:
    file: str
    reasons: List[str]


@dataclass
class InvalidKey:
    file: str
    key: str
    reasons: List[str]


@dataclass
class LocaleFileInfo:
    keys: Set[str]
    uses_flat_style: bool
    uses_tree_style: bool


@dataclass
class ProjectAudit:
    project: str
    missing_files: List[Dict[str, object]]
    key_mismatch: List[Mismatch]
    missing_in_locale: List[str]
    unused_in_locale: List[str]
    dynamic_prefixes: List[str]
    structure_violations: List[StructureViolation]
    invalid_keys: List[InvalidKey]


def strip_line_comments(line: str) -> str:
    result = []
    index = 0
    in_single = False
    in_double = False
    escaped = False
    while index < len(line):
        ch = line[index]
        if escaped:
            result.append(ch)
            escaped = False
            index += 1
            continue
        if ch == "\\":
            result.append(ch)
            escaped = True
            index += 1
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
            result.append(ch)
            index += 1
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
            result.append(ch)
            index += 1
            continue
        if not in_single and not in_double and ch == "/" and index + 1 < len(line) and line[index + 1] == "/":
            break
        result.append(ch)
        index += 1
    return "".join(result)


def normalize_extension(extension: str) -> str:
    normalized = extension.strip().lower()
    if not normalized:
        return normalized
    return normalized if normalized.startswith(".") else "." + normalized


def should_scan_code_file(code_file: Path, allowed_extensions: Set[str], scan_all_text_files: bool) -> bool:
    if not code_file.is_file():
        return False
    if "src/locales/" in code_file.as_posix():
        return False
    suffix = code_file.suffix.lower()
    if scan_all_text_files:
        return suffix not in BINARY_EXTENSIONS
    return suffix in allowed_extensions


def count_closing_braces(line: str) -> int:
    cleaned = strip_line_comments(line)
    cleaned = re.sub(r"'([^'\\]|\\.)*'", "''", cleaned)
    cleaned = re.sub(r'"([^"\\]|\\.)*"', '""', cleaned)
    return cleaned.count("}")


def parse_js_locale_file_info(file_path: Path) -> LocaleFileInfo:
    key_stack: List[str] = []
    keys: Set[str] = set()
    uses_flat_style = False
    uses_tree_style = False
    key_value = re.compile(r"^\s*(?:'([^']+)'|\"([^\"]+)\"|([A-Za-z_$][\w$-]*))\s*:\s*(.+?)\s*,?\s*$")
    key_only = re.compile(r"^\s*(?:'([^']+)'|\"([^\"]+)\"|([A-Za-z_$][\w$-]*))\s*:\s*$")

    with file_path.open("r", encoding="utf-8", errors="ignore") as file_obj:
        lines = file_obj.readlines()

    index = 0
    while index < len(lines):
        raw = lines[index]
        line = strip_line_comments(raw).rstrip()
        index += 1
        if not line:
            continue
        if line.lstrip().startswith("import "):
            continue
        if line.lstrip().startswith("export default"):
            continue

        matched = key_value.match(line)
        if matched:
            key = matched.group(1) or matched.group(2) or matched.group(3)
            value = matched.group(4).strip()
            if value.startswith("{"):
                if "." not in key:
                    uses_tree_style = True
                    key_stack.append(key)
                else:
                    uses_flat_style = True
            else:
                if "." in key:
                    full_key = key
                    uses_flat_style = True
                elif key_stack:
                    full_key = ".".join(key_stack + [key])
                    uses_tree_style = True
                else:
                    full_key = key
                    uses_flat_style = True
                if full_key not in ALLOWED_META_KEYS:
                    keys.add(full_key)
        else:
            matched = key_only.match(line)
            if matched:
                key = matched.group(1) or matched.group(2) or matched.group(3)
                next_line = ""
                peek_index = index
                while peek_index < len(lines):
                    candidate = strip_line_comments(lines[peek_index]).lstrip()
                    peek_index += 1
                    if not candidate:
                        continue
                    if candidate.startswith("import ") or candidate.startswith("export default"):
                        continue
                    next_line = candidate
                    break
                if next_line.startswith("{"):
                    if "." not in key:
                        uses_tree_style = True
                        key_stack.append(key)
                    else:
                        uses_flat_style = True
                else:
                    if "." in key:
                        full_key = key
                        uses_flat_style = True
                    elif key_stack:
                        full_key = ".".join(key_stack + [key])
                        uses_tree_style = True
                    else:
                        full_key = key
                        uses_flat_style = True
                    if full_key not in ALLOWED_META_KEYS:
                        keys.add(full_key)

        close_count = count_closing_braces(line)
        while close_count > 0 and key_stack:
            key_stack.pop()
            close_count -= 1

    return LocaleFileInfo(keys=keys, uses_flat_style=uses_flat_style, uses_tree_style=uses_tree_style)


def collect_locale_file_infos(project_root: Path, langs: List[str]) -> Dict[str, Dict[str, LocaleFileInfo]]:
    maps: Dict[str, Dict[str, LocaleFileInfo]] = {}
    lang_root = project_root / "src" / "locales" / "lang"

    for lang in langs:
        current: Dict[str, LocaleFileInfo] = {}
        folder = lang_root / lang
        if not folder.exists():
            maps[lang] = current
            continue
        for locale_file in sorted(folder.rglob("*.js")):
            rel_path = str(locale_file.relative_to(folder)).replace("\\", "/")
            current[rel_path] = parse_js_locale_file_info(locale_file)
        maps[lang] = current

    return maps


def collect_code_i18n_usage(
    project_root: Path,
    allowed_extensions: Set[str],
    scan_all_text_files: bool,
) -> Tuple[Set[str], Set[str]]:
    static_keys: Set[str] = set()
    dynamic_prefixes: Set[str] = set()
    src_dir = project_root / "src"
    if not src_dir.exists():
        return static_keys, dynamic_prefixes

    for code_file in src_dir.rglob("*"):
        if not should_scan_code_file(code_file, allowed_extensions, scan_all_text_files):
            continue

        text = code_file.read_text(encoding="utf-8", errors="ignore")
        for pattern in STATIC_KEY_PATTERNS:
            for matched in pattern.finditer(text):
                static_keys.add(matched.group(1))
        for pattern in DYNAMIC_PREFIX_PATTERNS:
            for matched in pattern.finditer(text):
                prefix = matched.group(1).strip()
                if prefix and not prefix.endswith("."):
                    prefix += "."
                dynamic_prefixes.add(prefix)

    return static_keys, dynamic_prefixes


def is_dynamic_covered(key: str, prefixes: Set[str]) -> bool:
    return any(key.startswith(prefix) for prefix in prefixes if prefix)


def is_ignored_unused_key(key: str) -> bool:
    return any(key.startswith(prefix) for prefix in IGNORE_UNUSED_KEY_PREFIXES)


def validate_rel_path(rel_path: str, max_module_depth: int) -> List[str]:
    path = PurePosixPath(rel_path)
    dir_parts = list(path.parts[:-1])
    stem = path.stem
    reasons: List[str] = []
    if len(dir_parts) > max_module_depth:
        reasons.append(f"module directory depth exceeds {max_module_depth}")
    for part in [*dir_parts, stem]:
        if not KEY_SEGMENT_PATTERN.fullmatch(part):
            reasons.append(f"invalid path segment '{part}'")
    return reasons


def build_expected_prefix(rel_path: str) -> str:
    path = PurePosixPath(rel_path)
    dir_parts = list(path.parts[:-1])
    return ".".join(dir_parts + [path.stem])


def is_shared_bundle(rel_path: str) -> bool:
    path = PurePosixPath(rel_path)
    return len(path.parts) == 1 and path.name in SHARED_BUNDLE_FILES


def is_mixed_key_style(file_info: LocaleFileInfo) -> bool:
    return file_info.uses_flat_style and file_info.uses_tree_style


def is_special_allowed_key(key: str) -> bool:
    return any(pattern.fullmatch(key) for pattern in SPECIAL_ALLOWED_KEY_PATTERNS)


def is_allowed_request_code_key(key: str) -> bool:
    matched = REQUEST_CODE_KEY_PATTERN.fullmatch(key)
    if not matched:
        return False
    return int(matched.group(1)) in HTTP_STATUS_CODES


def validate_key(key: str, expected_prefix: str, max_key_segments: int, shared_bundle: bool) -> List[str]:
    if is_special_allowed_key(key) or is_allowed_request_code_key(key):
        return []
    segments = key.split(".")
    reasons: List[str] = []
    if len(segments) < 1 or (not shared_bundle and len(segments) < 2):
        reasons.append("key must contain at least 2 segments")
    if len(segments) > max_key_segments:
        reasons.append(f"key segment count exceeds {max_key_segments}")
    for segment in segments:
        if not KEY_SEGMENT_PATTERN.fullmatch(segment):
            reasons.append(f"invalid segment '{segment}'")
            continue
        if PURE_DIGIT_SEGMENT_PATTERN.fullmatch(segment):
            reasons.append(f"pure digit segment '{segment}' is forbidden")
        if GENERIC_DIGIT_SEGMENT_PATTERN.fullmatch(segment):
            reasons.append(f"generic numeric segment '{segment}' is forbidden")
    if (
        not shared_bundle
        and expected_prefix
        and expected_prefix != "enum"
        and not (key == expected_prefix or key.startswith(expected_prefix + "."))
    ):
        reasons.append(f"key prefix must align with '{expected_prefix}'")
    return reasons


def audit_project(
    project_root: Path,
    langs: List[str],
    max_module_depth: int,
    max_key_segments: int,
    check_structure: bool,
    check_key_quality: bool,
    allowed_extensions: Set[str],
    scan_all_text_files: bool,
) -> ProjectAudit:
    file_infos = collect_locale_file_infos(project_root, langs)
    maps: Dict[str, Dict[str, Set[str]]] = {
        lang: {rel_path: info.keys for rel_path, info in lang_map.items()}
        for lang, lang_map in file_infos.items()
    }
    all_rels: Set[str] = set()
    for lang in langs:
        all_rels.update(maps.get(lang, {}).keys())

    missing_files: List[Dict[str, object]] = []
    for rel_path in sorted(all_rels):
        missing_langs = [lang for lang in langs if rel_path not in maps.get(lang, {})]
        if missing_langs:
            missing_files.append({"file": rel_path, "missing": missing_langs})

    key_mismatch: List[Mismatch] = []
    base_lang = langs[0]
    compare_langs = langs[1:]
    for rel_path in sorted(all_rels):
        if any(rel_path not in maps.get(lang, {}) for lang in langs):
            continue
        base_keys = maps[base_lang][rel_path]
        for lang in compare_langs:
            other_keys = maps[lang][rel_path]
            missing = sorted(base_keys - other_keys)
            extra = sorted(other_keys - base_keys)
            if missing or extra:
                key_mismatch.append(Mismatch(file=rel_path, lang=lang, missing=missing, extra=extra))

    structure_violations: List[StructureViolation] = []
    invalid_keys: List[InvalidKey] = []
    for rel_path in sorted(all_rels):
        if check_structure:
            reasons = validate_rel_path(rel_path, max_module_depth)
            if reasons:
                structure_violations.append(StructureViolation(file=rel_path, reasons=reasons))
        for lang in langs:
            file_info = file_infos.get(lang, {}).get(rel_path)
            if file_info is None:
                continue
            file_label = f"{lang}/{rel_path}"
            if check_structure and is_mixed_key_style(file_info):
                structure_violations.append(
                    StructureViolation(file=file_label, reasons=["flat and tree key styles cannot be mixed in one file"])
                )
            if check_key_quality:
                shared_bundle = is_shared_bundle(rel_path)
                expected_prefix = build_expected_prefix(rel_path)
                for key in sorted(file_info.keys):
                    reasons = validate_key(key, expected_prefix, max_key_segments, shared_bundle)
                    if reasons:
                        invalid_keys.append(InvalidKey(file=file_label, key=key, reasons=reasons))

    static_keys, dynamic_prefixes = collect_code_i18n_usage(project_root, allowed_extensions, scan_all_text_files)
    locale_all: Set[str] = set()
    locale_for_unused: Set[str] = set()
    for rel_path, key_set in maps.get(base_lang, {}).items():
        locale_all.update(key_set)
        if any(rel_path.endswith(name) for name in IGNORE_FILES_FOR_UNUSED):
            continue
        locale_for_unused.update(key_set)

    missing_in_locale = sorted(
        key for key in static_keys if key not in locale_all and not is_dynamic_covered(key, dynamic_prefixes)
    )
    unused_in_locale = sorted(
        key
        for key in locale_for_unused
        if key not in static_keys and not is_dynamic_covered(key, dynamic_prefixes) and not is_ignored_unused_key(key)
    )

    return ProjectAudit(
        project=project_root.name,
        missing_files=missing_files,
        key_mismatch=key_mismatch,
        missing_in_locale=missing_in_locale,
        unused_in_locale=unused_in_locale,
        dynamic_prefixes=sorted(dynamic_prefixes),
        structure_violations=structure_violations,
        invalid_keys=invalid_keys,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Vue2 i18n audit checker")
    parser.add_argument(
        "--workspace-root",
        default=".",
        help="Workspace root path (default: current directory)",
    )
    parser.add_argument(
        "--projects",
        nargs="+",
        default=["mapgis-manager", "mapgis-portal"],
        help="Project folders to audit",
    )
    parser.add_argument(
        "--langs",
        nargs="+",
        default=["zh-CN", "en-US", "zh-TW"],
        help="Language directories, first one is baseline",
    )
    parser.add_argument(
        "--json-output",
        default="",
        help="Optional path to save JSON report",
    )
    parser.add_argument(
        "--fail-on-unused",
        action="store_true",
        help="Treat unused keys as failure",
    )
    parser.add_argument(
        "--extra-extensions",
        nargs="*",
        default=[],
        help="Extra source file extensions to scan, for example: .mdx .sfc",
    )
    parser.add_argument(
        "--scan-all-text-files",
        action="store_true",
        help="Scan all text-like files under src instead of limiting to default extensions",
    )
    parser.add_argument(
        "--max-module-depth",
        type=int,
        default=1,
        help="Maximum directory depth below src/locales/lang/{lang}; default keeps only one subdirectory level",
    )
    parser.add_argument(
        "--max-key-segments",
        type=int,
        default=6,
        help="Maximum key segments separated by dots",
    )
    parser.add_argument(
        "--skip-structure-check",
        action="store_true",
        help="Skip locale file structure validation",
    )
    parser.add_argument(
        "--skip-key-quality-check",
        action="store_true",
        help="Skip key quality validation",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    root = Path(args.workspace_root).resolve()
    langs = args.langs
    allowed_extensions = set(DEFAULT_SCAN_EXTENSIONS)
    allowed_extensions.update(
        normalized for normalized in (normalize_extension(item) for item in args.extra_extensions) if normalized
    )

    results: List[ProjectAudit] = []
    failed = False

    for project_name in args.projects:
        project_root = root / project_name
        if not project_root.exists():
            print(f"[ERROR] Project not found: {project_root}")
            failed = True
            continue

        audit = audit_project(
            project_root=project_root,
            langs=langs,
            max_module_depth=args.max_module_depth,
            max_key_segments=args.max_key_segments,
            check_structure=not args.skip_structure_check,
            check_key_quality=not args.skip_key_quality_check,
            allowed_extensions=allowed_extensions,
            scan_all_text_files=args.scan_all_text_files,
        )
        results.append(audit)

        print(f"PROJECT={audit.project}")
        print(f"MISSING_FILES={len(audit.missing_files)}")
        print(f"KEY_MISMATCH={len(audit.key_mismatch)}")
        print(f"MISSING_IN_LOCALE={len(audit.missing_in_locale)}")
        print(f"INVALID_STRUCTURE={len(audit.structure_violations)}")
        print(f"INVALID_KEYS={len(audit.invalid_keys)}")
        print(f"UNUSED_IN_LOCALE={len(audit.unused_in_locale)}")

        if audit.dynamic_prefixes:
            print("DYNAMIC_PREFIXES=" + ",".join(audit.dynamic_prefixes))

        if audit.missing_files:
            failed = True
            print("--MISSING_FILES_TOP10--")
            for item in audit.missing_files[:10]:
                print(f"{item['file']}|missing={','.join(item['missing'])}")

        if audit.key_mismatch:
            failed = True
            print("--KEY_MISMATCH_TOP20--")
            for item in audit.key_mismatch[:20]:
                print(f"{item.file}|{item.lang}|missing={len(item.missing)}|extra={len(item.extra)}")

        if audit.missing_in_locale:
            failed = True
            print("--MISSING_IN_LOCALE_TOP30--")
            for key in audit.missing_in_locale[:30]:
                print(key)

        if audit.structure_violations:
            failed = True
            print("--INVALID_STRUCTURE_TOP20--")
            for item in audit.structure_violations[:20]:
                print(f"{item.file}|{' ; '.join(item.reasons)}")

        if audit.invalid_keys:
            failed = True
            print("--INVALID_KEYS_TOP30--")
            for item in audit.invalid_keys[:30]:
                print(f"{item.file}|{item.key}|{' ; '.join(item.reasons)}")

        if args.fail_on_unused and audit.unused_in_locale:
            failed = True
            print("--UNUSED_IN_LOCALE_TOP30--")
            for key in audit.unused_in_locale[:30]:
                print(key)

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
