"""Rules and streaming CSV checks."""

from __future__ import annotations

import csv
import io
import os
import re
from dataclasses import dataclass, field
from typing import Dict, Iterator, List, Optional, Tuple

RULE = re.compile(r"^(?P<child>[^\s:]+):(?P<ccol>[^\s:]+)\s*->\s*(?P<parent>[^\s:]+):(?P<pcol>[^\s:]+)$")


class Refusal(Exception):
    """Input cannot be read safely; say why and stop."""

    def __init__(self, path: str, reason: str, row: Optional[int] = None):
        self.path = path
        self.reason = reason
        self.row = row
        super().__init__(self.message)

    @property
    def message(self) -> str:
        where = f"{self.path}" + (f" row {self.row}" if self.row else "")
        return f"{where}: {self.reason}"


@dataclass
class Rule:
    child: str
    child_column: str
    parent: str
    parent_column: str
    line: int = 0
    base: str = ""

    def _short(self, path: str) -> str:
        if self.base:
            try:
                return os.path.relpath(path, self.base)
            except ValueError:
                return path
        return path

    def describe(self) -> str:
        return (f"{self._short(self.child)}:{self.child_column} -> "
                f"{self._short(self.parent)}:{self.parent_column}")

    @property
    def child_label(self) -> str:
        return self._short(self.child)

    @property
    def parent_label(self) -> str:
        return self._short(self.parent)


@dataclass
class RuleResult:
    rule: Rule
    parent_rows: int = 0
    child_rows: int = 0
    orphans: int = 0
    orphan_samples: List[Tuple[int, str]] = field(default_factory=list)
    empty_child: int = 0
    empty_child_samples: List[Tuple[int, str]] = field(default_factory=list)
    duplicate_parent: int = 0
    duplicate_samples: List[Tuple[str, List[int]]] = field(default_factory=list)
    empty_parent: int = 0

    @property
    def clean(self) -> bool:
        return not (self.orphans or self.empty_child or self.duplicate_parent or self.empty_parent)


def parse_rules(path: str) -> List[Rule]:
    rules: List[Rule] = []
    base = os.path.dirname(os.path.abspath(path))
    try:
        with open(path, "r", encoding="utf-8") as fh:
            lines = fh.readlines()
    except OSError as exc:
        raise Refusal(path, f"cannot read the rules file: {exc.strerror}")
    for number, raw in enumerate(lines, start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = RULE.match(line)
        if not match:
            raise Refusal(path, "not a rule; expected child.csv:column -> parent.csv:column",
                          row=number)
        rules.append(Rule(
            child=os.path.join(base, match.group("child")),
            child_column=match.group("ccol"),
            parent=os.path.join(base, match.group("parent")),
            parent_column=match.group("pcol"),
            line=number,
            base=base,
        ))
    if not rules:
        raise Refusal(path, "no rules found")
    return rules


def _check_prefix(path: str) -> None:
    try:
        with open(path, "rb") as fh:
            head = fh.read(4)
    except OSError as exc:
        raise Refusal(path, f"cannot open: {exc.strerror}")
    if head.startswith(b"\xff\xfe") or head.startswith(b"\xfe\xff"):
        raise Refusal(path, "file starts with a UTF-16 byte order mark; convert it to UTF-8 first")
    if head.startswith(b"\xff\xfe\x00\x00") or head.startswith(b"\x00\x00\xfe\xff"):
        raise Refusal(path, "file starts with a UTF-32 byte order mark; convert it to UTF-8 first")


def _check_line_endings(path: str, sample_bytes: int = 4 * 1024 * 1024) -> None:
    try:
        with open(path, "rb") as fh:
            sample = fh.read(sample_bytes)
    except OSError as exc:
        raise Refusal(path, f"cannot open: {exc.strerror}")
    crlf = sample.count(b"\r\n")
    lf = sample.count(b"\n") - crlf
    if crlf and lf:
        raise Refusal(path, f"mixed line endings in the first {len(sample)} bytes "
                            f"({crlf} CRLF, {lf} LF); normalise the file first")


def read_header(path: str) -> List[str]:
    _check_prefix(path)
    _check_line_endings(path)
    try:
        with open(path, "r", encoding="utf-8", newline="") as fh:
            reader = csv.reader(fh)
            header = next(reader, None)
    except UnicodeDecodeError as exc:
        raise Refusal(path, f"not valid UTF-8 at byte {exc.start}")
    except csv.Error as exc:
        raise Refusal(path, f"cannot parse as CSV: {exc}")
    if not header:
        raise Refusal(path, "file is empty")
    if any(not name.strip() for name in header):
        raise Refusal(path, "header has an empty column name")
    seen = {}
    for index, name in enumerate(header, start=1):
        if name in seen:
            raise Refusal(path, f"column {name!r} appears twice (positions {seen[name]} and {index})")
        seen[name] = index
    return header


def iter_rows(path: str, header: List[str]) -> Iterator[Tuple[int, List[str]]]:
    """Yield (csv row number, row). Row numbers count records, not physical lines."""
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        next(reader, None)
        for number, row in enumerate(reader, start=2):
            if not row:
                continue
            if len(row) != len(header):
                raise Refusal(path, f"ragged row: {len(row)} fields, header has {len(header)}",
                              row=number)
            yield number, row


def column_index(header: List[str], column: str, path: str) -> int:
    try:
        return header.index(column)
    except ValueError:
        raise Refusal(path, f"no column {column!r}; header has: {', '.join(header)}")


def check_rule(rule: Rule, samples: int = 5) -> RuleResult:
    result = RuleResult(rule=rule)
    parent_header = read_header(rule.parent)
    parent_index = column_index(parent_header, rule.parent_column, rule.parent)
    child_header = read_header(rule.child)
    child_index = column_index(child_header, rule.child_column, rule.child)

    keys: Dict[str, int] = {}
    duplicate_rows: Dict[str, List[int]] = {}
    for number, row in iter_rows(rule.parent, parent_header):
        result.parent_rows += 1
        key = row[parent_index]
        if not key:
            result.empty_parent += 1
            continue
        if key in keys:
            result.duplicate_parent += 1
            rows = duplicate_rows.setdefault(key, [keys[key]])
            if len(rows) < 4:
                rows.append(number)
        else:
            keys[key] = number

    for key, rows in duplicate_rows.items():
        if len(result.duplicate_samples) >= samples:
            break
        result.duplicate_samples.append((key, rows))

    for number, row in iter_rows(rule.child, child_header):
        result.child_rows += 1
        key = row[child_index]
        if not key:
            result.empty_child += 1
            if len(result.empty_child_samples) < samples:
                result.empty_child_samples.append((number, ""))
            continue
        if key not in keys:
            result.orphans += 1
            if len(result.orphan_samples) < samples:
                result.orphan_samples.append((number, key))
    return result
