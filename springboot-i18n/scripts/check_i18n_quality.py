#!/usr/bin/env python3
"""Offline i18n quality checker for Spring Boot multi-module projects.

Checks performed:
1) Duplicate i18n file names across modules (e.g. universal-messages_zh_CN.properties).
2) Single Maven module must have exactly one i18n basename.
3) Duplicate keys inside a single properties file.
4) Duplicate keys across different files under the same locale.
5) Forbid i18n files without locale suffix (e.g. messages.properties).
6) By default require locale files for each basename: zh_CN / en_US.
7) Ensure key consistency across the required locales under same basename.
8) Ensure all keys used by I18nUtils.getMessage("...") exist in i18n bundles.
9) Ensure all keys in i18n bundles are referenced by Java/resources/migration SQL.
10) Ensure key definition module aligns with Java call module (no cross-module key hosting).

The script exits with code 1 if any issue is found, otherwise exits with code 0.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Tuple, Optional

LOCALE_PATTERN = re.compile(r"[_-]([a-zA-Z]{2,3}(?:_[a-zA-Z]{2,3})?)\.properties$")
I18N_CALL_PATTERN = re.compile(r'I18nUtils\.getMessage\(\s*"([^"]+)"')
KEY_TOKEN_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9_.-]*\.[A-Za-z0-9_.-]+")
VALIDATION_KEY_PATTERN = re.compile(r"\{([A-Za-z][A-Za-z0-9_.-]*\.[A-Za-z0-9_.-]+)\}")
DEFAULT_REQUIRED_LOCALES = ("zh_CN", "en_US", "zh_TW")
CODE_EXTENSIONS = {".java", ".xml", ".yml", ".yaml", ".properties", ".kt", ".groovy", ".sql"}
MIGRATION_SQL_DIR = Path("mapgis-server/src/main/resources/data/migration")


def resolve_required_locales() -> Tuple[str, ...]:
    return DEFAULT_REQUIRED_LOCALES


def format_locale_list(required_locales: Tuple[str, ...]) -> str:
    return "/".join(required_locales)


@dataclass(frozen=True)
class KeyHit:
    file: Path
    line: int


@dataclass(frozen=True)
class BundleGroup:
    group_id: str
    files_by_locale: Dict[str, Path]


def find_i18n_files(root: Path) -> List[Path]:
    files: List[Path] = []
    for p in root.rglob("*.properties"):
        parts = p.parts
        # Match */src/main/resources/i18n/*.properties
        if len(parts) < 5:
            continue
        if tuple(parts[-5:-1]) == ("src", "main", "resources", "i18n"):
            files.append(p)
    files.sort()
    return files


def build_bundle_groups(files: List[Path]) -> Dict[str, Dict[str, Path]]:
    groups: Dict[str, Dict[str, Path]] = defaultdict(dict)
    for p in files:
        locale = extract_locale(p.name)
        stem = p.stem
        if locale == "default":
            base = stem
        else:
            base = re.sub(rf"[_-]{re.escape(locale)}$", "", stem)
        group_id = f"{p.parent.as_posix()}/{base}"
        groups[group_id][locale] = p
    return groups


def module_dir_for_i18n_file(path: Path) -> Optional[Path]:
    """Return Maven module dir for .../src/main/resources/i18n/*.properties."""
    parts = path.parts
    marker = ("src", "main", "resources", "i18n")
    for i in range(len(parts) - len(marker) + 1):
        if tuple(parts[i : i + len(marker)]) == marker:
            if i - 1 >= 0:
                return Path(*parts[: i - 1 + 1])
            return None
    return None


def module_dir_for_source_file(path: Path) -> Optional[Path]:
    """Return Maven module dir for .../src/main/... source/resource files."""
    parts = path.parts
    marker = ("src", "main")
    for i in range(len(parts) - len(marker) + 1):
        if tuple(parts[i : i + len(marker)]) == marker:
            if i - 1 >= 0:
                return Path(*parts[: i - 1 + 1])
            return None
    return None


def is_allowed_module_alignment_exception(def_mods: set[Path], call_mods: set[Path]) -> bool:
    """Allow documented cross-module i18n hosting exceptions."""
    for d in def_mods:
        d_posix = d.as_posix()
        if not d_posix.endswith("mapgis-igs-workflow/mapgis-igs-workflow-host"):
            continue
        for c in call_mods:
            c_posix = c.as_posix()
            if c_posix.endswith("mapgis-igs-workflow/mapgis-igs-workflow-library"):
                return True
    return False


def extract_locale(file_name: str) -> str:
    m = LOCALE_PATTERN.search(file_name)
    if m:
        return m.group(1)
    return "default"


def has_locale_suffix(file_name: str) -> bool:
    return LOCALE_PATTERN.search(file_name) is not None


def first_unescaped_separator(s: str) -> int:
    escaped = False
    for idx, ch in enumerate(s):
        if escaped:
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            continue
        if ch in ("=", ":"):
            return idx
        if ch.isspace():
            return idx
    return -1


def parse_properties_keys(path: Path) -> Tuple[Dict[str, int], Dict[str, List[int]]]:
    """Return first line for each key and duplicated key lines within one file."""
    first_line_by_key: Dict[str, int] = {}
    duplicated_lines_by_key: Dict[str, List[int]] = defaultdict(list)

    with path.open("r", encoding="utf-8") as f:
        for line_no, raw in enumerate(f, start=1):
            line = raw.strip()
            if not line or line.startswith("#") or line.startswith("!"):
                continue

            sep = first_unescaped_separator(line)
            if sep <= 0:
                continue

            key = line[:sep].rstrip()
            if not key:
                continue

            if key in first_line_by_key:
                duplicated_lines_by_key[key].append(line_no)
            else:
                first_line_by_key[key] = line_no

    return first_line_by_key, duplicated_lines_by_key


def find_source_files_for_usage(root: Path) -> List[Path]:
    files: List[Path] = []
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        if p.suffix.lower() not in CODE_EXTENSIONS:
            continue
        path_text = p.as_posix()
        if "/src/main/" not in path_text:
            continue
        if "/src/main/resources/i18n/" in path_text:
            continue
        files.append(p)
    files.sort()
    return files


def collect_i18nutils_calls(root: Path) -> Dict[str, List[KeyHit]]:
    hits: Dict[str, List[KeyHit]] = defaultdict(list)
    for p in root.rglob("*.java"):
        if "/src/test/" in p.as_posix():
            continue
        with p.open("r", encoding="utf-8") as f:
            for line_no, raw in enumerate(f, start=1):
                for m in I18N_CALL_PATTERN.finditer(raw):
                    key = m.group(1)
                    hits[key].append(KeyHit(file=p, line=line_no))
    return hits


def collect_key_usage_in_sources(root: Path, key_set: set[str]) -> set[str]:
    used: set[str] = set()
    for p in find_source_files_for_usage(root):
        text = p.read_text(encoding="utf-8", errors="ignore")
        for m in KEY_TOKEN_PATTERN.finditer(text):
            token = m.group(0)
            if token in key_set:
                used.add(token)
        if p.suffix.lower() == ".java":
            for m in VALIDATION_KEY_PATTERN.finditer(text):
                token = m.group(1)
                if token in key_set:
                    used.add(token)
    return used


def collect_key_usage_in_migration_sql(root: Path, key_set: set[str]) -> set[str]:
    used: set[str] = set()
    migration_dir = root / MIGRATION_SQL_DIR
    if not migration_dir.exists() or not migration_dir.is_dir():
        return used
    for p in migration_dir.rglob("*.sql"):
        text = p.read_text(encoding="utf-8", errors="ignore")
        for m in KEY_TOKEN_PATTERN.finditer(text):
            token = m.group(0)
            if token in key_set:
                used.add(token)
    return used


def prune_unused_keys(files: List[Path], unused_keys: set[str]) -> Dict[str, int]:
    removed_per_file: Dict[str, int] = {}
    for p in files:
        removed = 0
        output_lines: List[str] = []
        with p.open("r", encoding="utf-8") as f:
            for raw in f:
                stripped = raw.strip()
                if not stripped or stripped.startswith("#") or stripped.startswith("!"):
                    output_lines.append(raw)
                    continue
                sep = first_unescaped_separator(stripped)
                if sep <= 0:
                    output_lines.append(raw)
                    continue
                key = stripped[:sep].rstrip()
                if key in unused_keys:
                    removed += 1
                    continue
                output_lines.append(raw)
        if removed > 0:
            with p.open("w", encoding="utf-8") as f:
                f.writelines(output_lines)
            removed_per_file[p.as_posix()] = removed
    return removed_per_file


def rel(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root)).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")


def check_duplicates(
    root: Path,
    required_locales: Tuple[str, ...],
    check_no_suffix_files: bool,
    check_required_locales: bool,
    check_locale_key_consistency: bool,
    check_i18n_call_keys_exist: bool,
    check_all_bundle_keys_used: bool,
    check_duplicate_names: bool,
    check_single_basename_per_module: bool,
    check_duplicate_keys_in_file: bool,
    check_duplicate_keys_cross_file: bool,
    check_key_module_alignment: bool,
    prune_unused_bundle_keys: bool,
) -> int:
    files = find_i18n_files(root)
    if not files:
        print(f"[WARN] No i18n properties files found under: {root}")
        return 0

    failed = False
    groups = build_bundle_groups(files)
    key_first_hit: Dict[str, List[KeyHit]] = defaultdict(list)

    if check_no_suffix_files:
        no_suffix_files = [p for p in files if not has_locale_suffix(p.name)]
        if no_suffix_files:
            failed = True
            examples = [f"*_{loc}.properties" for loc in required_locales]
            print("[ERROR] i18n files without locale suffix are forbidden:")
            print(f"        Use explicit locale suffix files like {', '.join(examples)}")
            for p in sorted(no_suffix_files):
                print(f"  - {rel(p, root)}")
            print()

    if check_duplicate_names:
        by_name: Dict[str, List[Path]] = defaultdict(list)
        for p in files:
            by_name[p.name].append(p)

        duplicate_name_groups = {k: v for k, v in by_name.items() if len(v) > 1}
        if duplicate_name_groups:
            failed = True
            print("[ERROR] Duplicate i18n file names found:")
            for name in sorted(duplicate_name_groups):
                print(f"  - {name}")
                for p in sorted(duplicate_name_groups[name]):
                    print(f"      {rel(p, root)}")
            print()

    if check_single_basename_per_module:
        module_to_basenames: Dict[Path, set[str]] = defaultdict(set)
        for p in files:
            module_dir = module_dir_for_i18n_file(p)
            if module_dir is None:
                continue
            locale = extract_locale(p.name)
            stem = p.stem
            base = stem if locale == "default" else re.sub(rf"[_-]{re.escape(locale)}$", "", stem)
            module_to_basenames[module_dir].add(base)

        multi_basename_modules = {
            module: sorted(bases)
            for module, bases in module_to_basenames.items()
            if len(bases) > 1
        }
        if multi_basename_modules:
            failed = True
            print("[ERROR] A single Maven module must have exactly one i18n basename:")
            for module, bases in sorted(multi_basename_modules.items(), key=lambda x: x[0].as_posix()):
                print(f"  - {rel(module, root)}")
                print(f"      basenames={bases}")
            print()

    locale_key_hits: Dict[Tuple[str, str], List[KeyHit]] = defaultdict(list)

    for p in files:
        first_line_by_key, duplicated_lines_by_key = parse_properties_keys(p)
        locale = extract_locale(p.name)

        if check_duplicate_keys_in_file and duplicated_lines_by_key:
            failed = True
            print(f"[ERROR] Duplicate keys in file: {rel(p, root)}")
            for key in sorted(duplicated_lines_by_key):
                first_line = first_line_by_key[key]
                for dup_line in duplicated_lines_by_key[key]:
                    print(f"  - {key} @ {first_line},{dup_line}")
            print()

        for key, line in first_line_by_key.items():
            key_first_hit[key].append(KeyHit(file=p, line=line))

        if check_duplicate_keys_cross_file:
            for key, line in first_line_by_key.items():
                locale_key_hits[(locale, key)].append(KeyHit(file=p, line=line))

    if check_required_locales:
        missing_locale_groups = []
        for group_id, files_by_locale in groups.items():
            missing = [loc for loc in required_locales if loc not in files_by_locale]
            if missing:
                missing_locale_groups.append((group_id, sorted(files_by_locale.keys()), missing))
        if missing_locale_groups:
            failed = True
            print("[ERROR] Missing required locale files for i18n basename groups:")
            for group_id, have, missing in sorted(missing_locale_groups):
                print(f"  - {group_id}")
                print(f"      have={have}, missing={missing}")
            print()

    if check_locale_key_consistency:
        key_consistency_errors = []
        for group_id, files_by_locale in groups.items():
            # only check consistency when all required locales exist
            if any(loc not in files_by_locale for loc in required_locales):
                continue
            keys_by_locale: Dict[str, set[str]] = {}
            union_keys: set[str] = set()
            for loc in required_locales:
                first_line_by_key, _ = parse_properties_keys(files_by_locale[loc])
                ks = set(first_line_by_key.keys())
                keys_by_locale[loc] = ks
                union_keys |= ks
            for loc in required_locales:
                missing_keys = sorted(union_keys - keys_by_locale[loc])
                if missing_keys:
                    key_consistency_errors.append((group_id, loc, missing_keys))
        if key_consistency_errors:
            failed = True
            print(f"[ERROR] Locale key inconsistency detected ({format_locale_list(required_locales)}):")
            for group_id, loc, missing_keys in key_consistency_errors:
                print(f"  - {group_id} [{loc}] missing {len(missing_keys)} key(s)")
                for key in missing_keys[:30]:
                    print(f"      {key}")
                if len(missing_keys) > 30:
                    print("      ...")
            print()

    if check_i18n_call_keys_exist:
        i18n_call_hits = collect_i18nutils_calls(root)
        bundle_key_set = set(key_first_hit.keys())
        missing_call_keys = sorted([k for k in i18n_call_hits.keys() if k not in bundle_key_set])
        if missing_call_keys:
            failed = True
            print("[ERROR] I18nUtils.getMessage keys missing in i18n bundles:")
            for key in missing_call_keys:
                print(f"  - {key}")
                for hit in i18n_call_hits[key][:20]:
                    print(f"      {rel(hit.file, root)}:{hit.line}")
                if len(i18n_call_hits[key]) > 20:
                    print("      ...")
            print()

    if check_key_module_alignment:
        i18n_call_hits = collect_i18nutils_calls(root)
        key_def_modules: Dict[str, set[Path]] = defaultdict(set)
        key_call_modules: Dict[str, set[Path]] = defaultdict(set)

        for key, hits in key_first_hit.items():
            for hit in hits:
                mod = module_dir_for_i18n_file(hit.file)
                if mod is not None:
                    key_def_modules[key].add(mod)

        for key, hits in i18n_call_hits.items():
            for hit in hits:
                mod = module_dir_for_source_file(hit.file)
                if mod is not None:
                    key_call_modules[key].add(mod)

        misaligned: List[Tuple[str, List[Path], List[Path]]] = []
        for key, call_mods in key_call_modules.items():
            def_mods = key_def_modules.get(key, set())
            if not def_mods or not call_mods:
                continue
            if def_mods.isdisjoint(call_mods):
                if is_allowed_module_alignment_exception(def_mods, call_mods):
                    continue
                misaligned.append((key, sorted(def_mods, key=lambda p: p.as_posix()), sorted(call_mods, key=lambda p: p.as_posix())))

        if misaligned:
            failed = True
            print("[ERROR] Key module alignment violations (definition module differs from Java call module):")
            for key, def_mods, call_mods in misaligned:
                print(f"  - {key}")
                print(f"      defined_modules={[rel(m, root) for m in def_mods]}")
                print(f"      call_modules={[rel(m, root) for m in call_mods]}")
                for hit in i18n_call_hits.get(key, [])[:5]:
                    print(f"      call_at={rel(hit.file, root)}:{hit.line}")
            print()

    if check_all_bundle_keys_used:
        bundle_key_set = set(key_first_hit.keys())
        used_keys = collect_key_usage_in_sources(root, bundle_key_set)
        used_keys |= collect_key_usage_in_migration_sql(root, bundle_key_set)
        unused_keys = sorted(bundle_key_set - used_keys)
        if unused_keys:
            failed = True
            print("[ERROR] Unused i18n keys (not referenced by code/resources):")
            for key in unused_keys[:200]:
                print(f"  - {key}")
                for hit in key_first_hit.get(key, [])[:5]:
                    print(f"      defined at {rel(hit.file, root)}:{hit.line}")
            if len(unused_keys) > 200:
                print(f"  ... and {len(unused_keys) - 200} more")
            print()

            if prune_unused_bundle_keys:
                removed_per_file = prune_unused_keys(files, set(unused_keys))
                print("[INFO] Pruned unused keys from i18n bundles:")
                for file_name, count in sorted(removed_per_file.items()):
                    print(f"  - {rel(Path(file_name), root)}: removed {count}")
                if not removed_per_file:
                    print("  - No keys were pruned.")
                print()

    if check_duplicate_keys_cross_file:
        duplicate_cross_file = {
            pair: hits
            for pair, hits in locale_key_hits.items()
            if len({h.file for h in hits}) > 1
        }
        if duplicate_cross_file:
            failed = True
            print("[ERROR] Duplicate keys across files under same locale:")
            for (locale, key) in sorted(duplicate_cross_file):
                print(f"  - locale={locale}, key={key}")
                for hit in sorted(duplicate_cross_file[(locale, key)], key=lambda x: str(x.file)):
                    print(f"      {rel(hit.file, root)}:{hit.line}")
            print()

    if failed:
        print("Result: FAILED")
        return 1

    print("Result: PASSED (no i18n duplicate file names/keys found)")
    return 0


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Check i18n bundle quality in Spring Boot multi-module project."
    )
    parser.add_argument(
        "--root",
        default="mapgis-boot",
        help="Project root to scan (default: auto-locate mapgis-boot from script location or use this value).",
    )
    parser.add_argument(
        "--skip-no-suffix-files",
        action="store_true",
        help="Skip check that forbids i18n files without locale suffix.",
    )
    parser.add_argument(
        "--include-zh-tw",
        action="store_true",
        help="Deprecated and retained for compatibility; zh_TW is required by default.",
    )
    parser.add_argument(
        "--skip-required-locales",
        action="store_true",
        help="Skip required locale files check (default: zh_CN/en_US/zh_TW).",
    )
    parser.add_argument(
        "--skip-locale-key-consistency",
        action="store_true",
        help="Skip key consistency check across the required locales in the same basename group.",
    )
    parser.add_argument(
        "--skip-i18n-call-keys-exist",
        action="store_true",
        help="Skip check that I18nUtils.getMessage keys must exist in i18n bundles.",
    )
    parser.add_argument(
        "--skip-all-bundle-keys-used",
        action="store_true",
        help="Skip check that bundle keys are referenced by code/resources.",
    )
    parser.add_argument(
        "--prune-unused-bundle-keys",
        action="store_true",
        help="Prune bundle keys not referenced by Java/resources/migration SQL after checks.",
    )
    parser.add_argument(
        "--skip-duplicate-names",
        action="store_true",
        help="Skip duplicate file name check.",
    )
    parser.add_argument(
        "--skip-single-basename-per-module",
        action="store_true",
        help="Skip check that each Maven module must contain only one i18n basename.",
    )
    parser.add_argument(
        "--skip-duplicate-keys-in-file",
        action="store_true",
        help="Skip duplicate key check inside a single file.",
    )
    parser.add_argument(
        "--skip-duplicate-keys-cross-file",
        action="store_true",
        help="Skip duplicate key check across files under same locale.",
    )
    parser.add_argument(
        "--skip-key-module-alignment",
        action="store_true",
        help="Skip check that i18n key definition module aligns with Java call module.",
    )
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    # If user left the default marker "mapgis-boot", try to auto-locate the
    # actual `mapgis-boot` directory by searching parent directories from the
    # script location. This makes the script runnable from the skill folder.
    def locate_default_root() -> Optional[Path]:
        start = Path(__file__).resolve().parent
        for parent in [start] + list(start.parents):
            candidate = parent / "mapgis-boot"
            if candidate.exists() and candidate.is_dir():
                return candidate.resolve()
        # fallback: look for git root that contains mapgis-boot
        for parent in [start] + list(start.parents):
            if (parent / ".git").exists():
                candidate = parent / "mapgis-boot"
                if candidate.exists() and candidate.is_dir():
                    return candidate.resolve()
        return None

    if args.root == "mapgis-boot":
        auto = locate_default_root()
        if auto is None:
            print(
                f"[ERROR] Could not auto-locate 'mapgis-boot' from script location."
            )
            print("Either run this from the repository root or provide --root path.")
            return 2
        root = auto
    else:
        root = Path(args.root).resolve()
        if not root.exists() or not root.is_dir():
            print(f"[ERROR] Invalid root directory: {root}")
            return 2

    required_locales = resolve_required_locales()

    return check_duplicates(
        root=root,
        required_locales=required_locales,
        check_no_suffix_files=not args.skip_no_suffix_files,
        check_required_locales=not args.skip_required_locales,
        check_locale_key_consistency=not args.skip_locale_key_consistency,
        check_i18n_call_keys_exist=not args.skip_i18n_call_keys_exist,
        check_all_bundle_keys_used=not args.skip_all_bundle_keys_used,
        check_duplicate_names=not args.skip_duplicate_names,
        check_single_basename_per_module=not args.skip_single_basename_per_module,
        check_duplicate_keys_in_file=not args.skip_duplicate_keys_in_file,
        check_duplicate_keys_cross_file=not args.skip_duplicate_keys_cross_file,
        check_key_module_alignment=not args.skip_key_module_alignment,
        prune_unused_bundle_keys=args.prune_unused_bundle_keys,
    )


if __name__ == "__main__":
    sys.exit(main())
