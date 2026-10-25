#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
find_symbol.py — NLWeb-Intern Project Symbol Finder
================================================================================

DESCRIPTION
-----------
  A static-analysis utility for the NLWeb-Intern codebase that:
    1. Reads `nlweb-intern/project_paths.txt` to discover all Python source files.
    2. For each queried keyword (class name, function name, or regex pattern),
       determines:
         • DEFINED IN — files where `class <kw>` or `def <kw>` appears.
         • USED IN    — files where the keyword is referenced outside a definition
                        (imports, calls, type hints, assignments, decorators, …).
    3. Reports results as a human-readable terminal report (default) or as
       structured JSON suitable for piping / further processing (--json).

PLACEMENT & INVOCATION
-----------------------
  Place this script at:  nlweb-intern/find_symbol.py
  Run from the repository root — the directory that *contains* nlweb-intern/:

      python find_symbol.py --keyword ConfigLoader

  Or run it directly from inside nlweb-intern/:

      cd nlweb-intern
      python find_symbol.py --keyword ConfigLoader

QUICK-START EXAMPLES
--------------------
  # Single symbol search (class or function)
  python nlweb-intern/find_symbol.py -k EmbeddingProvider

  # Multiple symbols in one pass
  python nlweb-intern/find_symbol.py -k generate_answer deep_research BaseHandler

  # Show matching source lines and line numbers
  python nlweb-intern/find_symbol.py -k ranking --verbose

  # Show matching lines plus 3 lines of surrounding context
  python nlweb-intern/find_symbol.py -k ranking -C 3

  # Restrict to class definitions only
  python nlweb-intern/find_symbol.py -k LLMProvider --type class

  # Restrict to function definitions only
  python nlweb-intern/find_symbol.py -k get_embeddings --type def

  # Use a regular expression as the keyword
  python nlweb-intern/find_symbol.py -k ".*Handler" --regex

  # Case-insensitive search
  python nlweb-intern/find_symbol.py -k embedding --no-case

  # Disable word-boundary anchors (allow substring matches)
  python nlweb-intern/find_symbol.py -k embed --no-whole-word

  # Restrict the file scan to a specific sub-directory
  python nlweb-intern/find_symbol.py -k LLMProvider --subdir code/python/llm_providers

  # Include matches that appear inside comment lines
  python nlweb-intern/find_symbol.py -k TODO --include-comments

  # Show only counts (no file paths)
  python nlweb-intern/find_symbol.py -k BaseHandler --summary

  # Emit JSON output (useful for piping / scripting)
  python nlweb-intern/find_symbol.py -k ranking --json

  # Save JSON results to a file
  python nlweb-intern/find_symbol.py -k ranking --json > results.json

  # Specify custom paths file or base directory (for non-standard layouts)
  python nlweb-intern/find_symbol.py -k Retriever \
      --paths nlweb-intern/project_paths.txt \
      --base-dir /path/to/repo/root

ARGUMENT REFERENCE
------------------
  -k / --keyword / --keywords  SYMBOL [SYMBOL ...]   (required)
      One or more symbol names to search for. By default treated as literal
      whole-word strings; use --regex for regex patterns.

  --type {class,def,all}       (default: all)
      Filter the *definition* search:
        class → only `class <keyword>` declarations
        def   → only `def <keyword>` / `async def <keyword>` declarations
        all   → both class and def declarations

  --regex                      (flag, default: False)
      Treat each keyword as a Python regular expression instead of a literal.
      Incompatible with --whole-word (word-boundary anchors are not added).

  --no-case                    (flag, default: False)
      Perform case-insensitive matching.

  --whole-word                 (default: True)
      Match whole words only — \b word-boundary anchors are added automatically.

  --no-whole-word              (flag)
      Disable word-boundary anchors; allows substring / partial matches.
      Cannot be combined with --whole-word.

  -v / --verbose               (flag, default: False)
      Print the matching source line and its line number for every match.

  -C / --context N             (default: 0)
      Show N lines of context before and after each match (implies --verbose).

  --summary                    (flag, default: False)
      Print only file counts; suppress the individual file-path listings.

  --json                       (flag, default: False)
      Emit all results as a JSON object to stdout.

  --include-comments           (flag, default: False)
      Include matches found on pure-comment lines (lines beginning with `#`).
      Mixed lines (code + inline comment) are always included.

  --subdir PATH                (optional)
      Restrict the scan to paths containing this sub-path string.
      Example:  --subdir code/python/core

  --no-color                   (flag, default: False)
      Disable ANSI colour codes in terminal output.

  --paths FILE                 (optional)
      Explicit path to project_paths.txt.
      Auto-detected as <script_dir>/project_paths.txt when omitted.

  --base-dir DIR               (optional)
      Root directory used to resolve the paths listed in project_paths.txt.
      Auto-detected as the parent of the script's directory when omitted.

EXIT CODES
----------
  0  Success (even if no results were found)
  1  Fatal error (file not found, bad regex, …)

================================================================================
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class MatchEntry:
    """A single line that matched the keyword."""
    line_no: int
    line_text: str
    context_before: List[str] = field(default_factory=list)
    context_after: List[str] = field(default_factory=list)


@dataclass
class SymbolResult:
    """All findings for a single keyword."""
    keyword: str
    # rel_path  →  list of matches
    definitions: Dict[str, List[MatchEntry]] = field(default_factory=dict)
    usages: Dict[str, List[MatchEntry]] = field(default_factory=dict)

    # ── convenience properties ──────────────────────────────────────────────
    @property
    def total_def_files(self) -> int:
        return len(self.definitions)

    @property
    def total_use_files(self) -> int:
        return len(self.usages)

    @property
    def total_def_matches(self) -> int:
        return sum(len(v) for v in self.definitions.values())

    @property
    def total_use_matches(self) -> int:
        return sum(len(v) for v in self.usages.values())


# ---------------------------------------------------------------------------
# File discovery
# ---------------------------------------------------------------------------

def discover_python_files(
    paths_file: Path,
    base_dir: Path,
    subdir_filter: Optional[str] = None,
) -> List[Path]:
    """
    Parse *project_paths.txt* and return absolute Paths for every `.py` entry
    that (a) passes the optional sub-directory filter and (b) exists on disk.

    Parameters
    ----------
    paths_file    : Absolute path to project_paths.txt.
    base_dir      : Repository root; used to resolve relative entries.
    subdir_filter : When given, only entries whose string representation
                    contains this sub-path are returned.
    """
    found: List[Path] = []
    missing: List[str] = []

    with open(paths_file, "r", encoding="utf-8") as fh:
        for raw in fh:
            rel = raw.strip()
            if not rel or not rel.endswith(".py"):
                continue
            if subdir_filter and subdir_filter not in rel:
                continue
            full = base_dir / rel
            if full.exists():
                found.append(full)
            else:
                missing.append(rel)

    if missing:
        _warn(
            f"{len(missing)} path(s) listed in project_paths.txt were not "
            f"found on disk and will be skipped. "
            f"(First: {missing[0]})"
        )
    return found


# ---------------------------------------------------------------------------
# Pattern helpers
# ---------------------------------------------------------------------------

def build_patterns(
    keyword: str,
    *,
    is_regex: bool,
    whole_word: bool,
    case_sensitive: bool,
) -> Tuple[re.Pattern, re.Pattern, re.Pattern]:
    """
    Compile three patterns for use during the line-by-line scan:

      class_def_pattern — matches `class <keyword>(…):` or `class <keyword>:`
      func_def_pattern  — matches `def <keyword>(` or `async def <keyword>(`
      usage_pattern     — matches any occurrence of the keyword (used to
                          detect lines that contain the symbol at all, and then
                          to decide whether the line is a definition or a usage)
    """
    flags = 0 if case_sensitive else re.IGNORECASE

    if is_regex:
        # Trust the user's pattern as-is; no word boundaries added.
        core = keyword
    else:
        core = re.escape(keyword)
        if whole_word:
            core = r"\b" + core + r"\b"

    class_def_pat = re.compile(
        r"^\s*class\s+" + core + r"\s*[\(:\[]",
        flags,
    )
    func_def_pat = re.compile(
        r"^\s*(?:async\s+)?def\s+" + core + r"\s*\(",
        flags,
    )
    usage_pat = re.compile(core, flags)

    return class_def_pat, func_def_pat, usage_pat


# ---------------------------------------------------------------------------
# Core search
# ---------------------------------------------------------------------------

def search_symbol(
    keyword: str,
    py_files: List[Path],
    base_dir: Path,
    *,
    is_regex: bool = False,
    whole_word: bool = True,
    case_sensitive: bool = True,
    symbol_type: str = "all",
    include_comments: bool = False,
    context_lines: int = 0,
) -> SymbolResult:
    """
    Scan *py_files* for definitions of and references to *keyword*.

    A line is classified as a **definition** when it matches the
    `class <keyword>` or `def <keyword>` pattern (subject to `symbol_type`).
    Every other line that contains the keyword (and is not a pure comment
    when `include_comments=False`) is classified as a **usage**.

    Note: a single file can appear in *both* definitions and usages if,
    for instance, a class is instantiated within the same module that defines it.

    Parameters
    ----------
    keyword         : Symbol to search for.
    py_files        : Absolute paths of Python source files to scan.
    base_dir        : Repo root; used to derive relative display paths.
    is_regex        : Whether to treat keyword as a regex pattern.
    whole_word      : Whether to add \b word-boundary anchors.
    case_sensitive  : Whether the match is case-sensitive.
    symbol_type     : 'class', 'def', or 'all'.
    include_comments: When False, pure-comment lines (stripped → starts with #)
                      are skipped.  Mixed lines (code + inline comment) are
                      always included.
    context_lines   : Number of surrounding lines captured per match.
    """
    class_pat, func_pat, usage_pat = build_patterns(
        keyword,
        is_regex=is_regex,
        whole_word=whole_word,
        case_sensitive=case_sensitive,
    )
    result = SymbolResult(keyword=keyword)

    for py_file in py_files:
        try:
            text = py_file.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            _warn(f"Cannot read {py_file}: {exc}")
            continue

        lines = text.splitlines()
        n = len(lines)
        rel_path = _rel(py_file, base_dir)

        for idx, line in enumerate(lines):
            stripped = line.lstrip()

            # Fast-reject: pattern must appear somewhere on this line.
            if not usage_pat.search(line):
                continue

            # Pure-comment gate (stripped line starts with '#').
            is_pure_comment = stripped.startswith("#")
            if is_pure_comment and not include_comments:
                continue

            # Classify: definition or usage?
            is_class_def = bool(class_pat.match(line))
            is_func_def = bool(func_pat.match(line))

            if symbol_type == "class":
                is_def = is_class_def
            elif symbol_type == "def":
                is_def = is_func_def
            else:  # "all"
                is_def = is_class_def or is_func_def

            # Build context window.
            ctx_before: List[str] = []
            ctx_after: List[str] = []
            if context_lines > 0:
                ctx_before = lines[max(0, idx - context_lines): idx]
                ctx_after = lines[idx + 1: min(n, idx + 1 + context_lines)]

            entry = MatchEntry(
                line_no=idx + 1,
                line_text=line.rstrip(),
                context_before=ctx_before,
                context_after=ctx_after,
            )

            if is_def:
                result.definitions.setdefault(rel_path, []).append(entry)
            else:
                result.usages.setdefault(rel_path, []).append(entry)

    return result


# ---------------------------------------------------------------------------
# ANSI / display helpers
# ---------------------------------------------------------------------------

_BOLD = "\033[1m"
_DIM = "\033[2m"
_GREEN = "\033[92m"
_CYAN = "\033[96m"
_YELLOW = "\033[93m"
_MAGENTA = "\033[35m"
_RESET = "\033[0m"

_COLOR_ENABLED = True  # toggled via --no-color


def _c(text: str, code: str) -> str:
    """Apply ANSI colour code if colours are enabled and output is a tty."""
    if _COLOR_ENABLED and sys.stdout.isatty():
        return f"{code}{text}{_RESET}"
    return text


def _warn(msg: str) -> None:
    print(f"[WARN] {msg}", file=sys.stderr)


def _rel(path: Path, base_dir: Path) -> str:
    """Return a path string relative to base_dir, falling back to str(path)."""
    try:
        return str(path.relative_to(base_dir))
    except ValueError:
        return str(path)


# ---------------------------------------------------------------------------
# Output formatters
# ---------------------------------------------------------------------------

def _print_entries(entries: List[MatchEntry], verbose: bool) -> None:
    """Print the list of MatchEntry objects for one file."""
    if not verbose:
        return
    for entry in entries:
        for ctx in entry.context_before:
            print(f"         {_c('|', _DIM)} {ctx}")
        print(
            f"    {_c(str(entry.line_no).rjust(6), _YELLOW)} "
            f"{_c('→', _DIM)} {entry.line_text}"
        )
        for ctx in entry.context_after:
            print(f"         {_c('|', _DIM)} {ctx}")


def print_result(
    result: SymbolResult,
    *,
    verbose: bool,
    summary: bool,
) -> None:
    """Pretty-print a SymbolResult to stdout."""
    bar = "─" * 64

    print()
    print(_c(bar, _BOLD))
    print(_c(f"  SYMBOL : {result.keyword}", _BOLD))
    print(_c(bar, _BOLD))

    sections = [
        ("DEFINED IN", result.definitions, _GREEN,
         result.total_def_files, result.total_def_matches),
        ("USED IN", result.usages, _CYAN,
         result.total_use_files, result.total_use_matches),
    ]

    for title, file_map, color, n_files, n_matches in sections:
        header = (
            f"{title}"
            f"  ({n_files} file(s), {n_matches} occurrence(s))"
        )
        print()
        print(_c(f"  ▸ {header}", color))

        if not file_map:
            print("      (none)")
            continue

        if summary:
            # Counts already shown in the header; skip the file listing.
            continue

        for rel_path in sorted(file_map):
            entries = file_map[rel_path]
            occ = len(entries)
            print(
                f"      {rel_path}"
                f"  {_c(f'[{occ}]', _DIM)}"
            )
            _print_entries(entries, verbose)

    print()


def results_to_json(results: List[SymbolResult]) -> dict:
    """Serialise a list of SymbolResult objects to a JSON-compatible dict."""

    def _serialise_entries(entries: List[MatchEntry]) -> List[dict]:
        return [
            {
                "line_no": e.line_no,
                "line_text": e.line_text,
                "context_before": e.context_before,
                "context_after": e.context_after,
            }
            for e in entries
        ]

    out: dict = {}
    for r in results:
        out[r.keyword] = {
            "summary": {
                "defined_in_files": r.total_def_files,
                "defined_occurrences": r.total_def_matches,
                "used_in_files": r.total_use_files,
                "used_occurrences": r.total_use_matches,
            },
            "defined_in": {
                path: _serialise_entries(entries)
                for path, entries in sorted(r.definitions.items())
            },
            "used_in": {
                path: _serialise_entries(entries)
                for path, entries in sorted(r.usages.items())
            },
        }
    return out


# ---------------------------------------------------------------------------
# Argument parser
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="find_symbol.py",
        description=(
            "NLWeb-Intern symbol finder — locate class/function definitions "
            "and all usages across the codebase."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="For full documentation see the module docstring at the top of this file.",
    )

    # ── required ──────────────────────────────────────────────────────────
    parser.add_argument(
        "-k", "--keyword", "--keywords",
        dest="keywords",
        nargs="+",
        required=True,
        metavar="SYMBOL",
        help=(
            "One or more symbol names (class names, function names, or regex "
            "patterns when --regex is specified)."
        ),
    )

    # ── search behaviour ──────────────────────────────────────────────────
    parser.add_argument(
        "--type",
        dest="symbol_type",
        choices=["class", "def", "all"],
        default="all",
        help=(
            "Filter the definition search: 'class', 'def', or 'all' (default: all). "
            "Usages are always shown regardless of this setting."
        ),
    )
    parser.add_argument(
        "--regex",
        action="store_true",
        default=False,
        help=(
            "Treat keywords as Python regular expressions. "
            "Word-boundary anchors are NOT added automatically when this flag is set."
        ),
    )
    parser.add_argument(
        "--no-case",
        dest="case_insensitive",
        action="store_true",
        default=False,
        help="Case-insensitive matching.",
    )

    # Whole-word / no-whole-word are mutually exclusive.
    wb = parser.add_mutually_exclusive_group()
    wb.add_argument(
        "--whole-word",
        dest="whole_word",
        action="store_true",
        help="Match whole words only — \\b anchors are added (default).",
    )
    wb.add_argument(
        "--no-whole-word",
        dest="whole_word",
        action="store_false",
        help="Disable word-boundary anchors; allows substring/partial matches.",
    )
    parser.set_defaults(whole_word=True)

    parser.add_argument(
        "--include-comments",
        action="store_true",
        default=False,
        help=(
            "Include matches on pure-comment lines (lines beginning with '#'). "
            "Mixed lines (code followed by an inline comment) are always included."
        ),
    )
    parser.add_argument(
        "--subdir",
        default=None,
        metavar="PATH",
        help=(
            "Restrict the scan to files whose project-relative path "
            "contains this sub-path string. "
            "Example: --subdir code/python/core"
        ),
    )

    # ── output ────────────────────────────────────────────────────────────
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        default=False,
        help="Print matching source lines and line numbers for every match.",
    )
    parser.add_argument(
        "-C", "--context",
        dest="context_lines",
        type=int,
        default=0,
        metavar="N",
        help=(
            "Print N lines of context before and after each match. "
            "Implies --verbose."
        ),
    )
    parser.add_argument(
        "--summary",
        action="store_true",
        default=False,
        help="Show only file/occurrence counts; suppress individual file paths.",
    )
    parser.add_argument(
        "--json",
        dest="output_json",
        action="store_true",
        default=False,
        help="Emit all results as a JSON object to stdout.",
    )
    parser.add_argument(
        "--no-color",
        dest="no_color",
        action="store_true",
        default=False,
        help="Disable ANSI colour codes in terminal output.",
    )

    # ── paths ─────────────────────────────────────────────────────────────
    parser.add_argument(
        "--paths",
        dest="paths_file",
        default=None,
        metavar="FILE",
        help=(
            "Explicit path to project_paths.txt. "
            "Auto-detected as <script_dir>/project_paths.txt when omitted."
        ),
    )
    parser.add_argument(
        "--base-dir",
        default=None,
        metavar="DIR",
        help=(
            "Root directory for resolving paths listed in project_paths.txt. "
            "Auto-detected as the parent of the script directory when omitted."
        ),
    )

    return parser


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    # ── colour flag ────────────────────────────────────────────────────────
    global _COLOR_ENABLED
    _COLOR_ENABLED = not args.no_color

    # ── path resolution ────────────────────────────────────────────────────
    # Script lives at  nlweb-intern/find_symbol.py
    # Base dir (repo root) is therefore  ../  relative to the script.
    script_dir = Path(__file__).resolve().parent      # …/nlweb-intern/
    base_dir = (
        Path(args.base_dir).resolve()
        if args.base_dir
        else script_dir.parent                        # …/  (repo root)
    )
    paths_file = (
        Path(args.paths_file).resolve()
        if args.paths_file
        else script_dir / "project_paths.txt"
    )

    if not paths_file.exists():
        print(
            f"[ERROR] project_paths.txt not found at: {paths_file}\n"
            f"        Use --paths to specify its location explicitly.",
            file=sys.stderr,
        )
        return 1

    # ── file discovery ─────────────────────────────────────────────────────
    py_files = discover_python_files(
        paths_file,
        base_dir,
        subdir_filter=args.subdir,
    )
    if not py_files:
        print(
            "[ERROR] No Python files found. "
            "Check --paths, --base-dir, and --subdir.",
            file=sys.stderr,
        )
        return 1

    # Progress info goes to stderr so it doesn't pollute --json output.
    print(
        f"[INFO] Scanning {len(py_files)} Python file(s) "
        f"for {len(args.keywords)} keyword(s) …",
        file=sys.stderr,
    )

    # Context implies verbose.
    verbose = args.verbose or (args.context_lines > 0)

    # ── main search loop ───────────────────────────────────────────────────
    results: List[SymbolResult] = []

    for kw in args.keywords:
        try:
            result = search_symbol(
                kw,
                py_files,
                base_dir,
                is_regex=args.regex,
                whole_word=args.whole_word,
                case_sensitive=not args.case_insensitive,
                symbol_type=args.symbol_type,
                include_comments=args.include_comments,
                context_lines=args.context_lines,
            )
        except re.error as exc:
            print(
                f"[ERROR] Invalid regex pattern '{kw}': {exc}",
                file=sys.stderr,
            )
            return 1

        results.append(result)

    # ── output ─────────────────────────────────────────────────────────────
    if args.output_json:
        print(
            json.dumps(results_to_json(results), indent=2, ensure_ascii=False)
        )
    else:
        for result in results:
            print_result(result, verbose=verbose, summary=args.summary)

        # Final aggregate summary line.
        if len(results) > 1:
            total_def = sum(r.total_def_files for r in results)
            total_use = sum(r.total_use_files for r in results)
            print(
                _c(
                    f"  TOTAL across {len(results)} symbol(s): "
                    f"{total_def} definition-file(s), "
                    f"{total_use} usage-file(s).",
                    _MAGENTA,
                )
            )
            print()

    return 0


if __name__ == "__main__":
    sys.exit(main())
