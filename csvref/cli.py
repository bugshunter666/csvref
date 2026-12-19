"""Command line entry point for csvref."""

from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

from . import __version__
from .check import Refusal, RuleResult, check_rule, parse_rules

EXIT_CLEAN = 0
EXIT_FINDINGS = 1
EXIT_REFUSED = 2
EXIT_USAGE = 3


class Parser(argparse.ArgumentParser):
    """argparse exits 2 on a usage error, which would collide with "refused".

    Every code in this tool means exactly one thing, so usage errors exit 3.
    """

    def error(self, message):
        self.print_usage(sys.stderr)
        print(f"{self.prog}: {message}", file=sys.stderr)
        print("usage error: nothing was checked", file=sys.stderr)
        raise SystemExit(EXIT_USAGE)


def render(results: List[RuleResult], rules_path: str) -> str:
    out = [f"csvref {__version__}"]
    out.append(f"  rules: {rules_path} ({len(results)})")
    out.append("")
    for result in results:
        rule = result.rule
        out.append(f"{rule.child_label} ({result.child_rows} rows) -> "
                   f"{rule.parent_label} ({result.parent_rows} rows)")
        out.append(f"  rule {rule.describe()} (rules line {rule.line})")
        if result.clean:
            out.append("  ok")
        if result.orphans:
            out.append(f"  ! {result.orphans} orphan row(s): {rule.child_column} values not in "
                       f"{rule.parent_label}:{rule.parent_column}")
            for row, value in result.orphan_samples:
                out.append(f"      row {row}: {value}")
        if result.duplicate_parent:
            out.append(f"  ! {rule.parent_label}:{rule.parent_column} has "
                       f"{result.duplicate_parent} duplicate key row(s)")
            for key, rows in result.duplicate_samples:
                out.append(f"      {key} at rows {', '.join(str(r) for r in rows)}")
        if result.empty_child:
            out.append(f"  ! {result.empty_child} empty {rule.child_column} value(s) in {rule.child_label}")
            for row, _ in result.empty_child_samples:
                out.append(f"      row {row}")
        if result.empty_parent:
            out.append(f"  ! {result.empty_parent} empty {rule.parent_column} value(s) in {rule.parent_label}")
        out.append("")

    findings = [r for r in results if not r.clean]
    out.append("SUMMARY")
    out.append(f"  {len(results)} rule(s): {len(results) - len(findings)} clean, {len(findings)} with findings")
    if findings:
        out.append(f"  totals: {sum(r.orphans for r in findings)} orphan(s), "
                   f"{sum(r.duplicate_parent for r in findings)} duplicate parent key row(s), "
                   f"{sum(r.empty_child + r.empty_parent for r in findings)} empty key(s)")
    return "\n".join(out)


def as_json(results: List[RuleResult]) -> dict:
    return {
        "tool": "csvref",
        "version": __version__,
        "rules": [
            {
                "rule": r.rule.describe(),
                "rules_line": r.rule.line,
                "child_rows": r.child_rows,
                "parent_rows": r.parent_rows,
                "clean": r.clean,
                "orphans": r.orphans,
                "orphan_samples": [{"row": row, "value": value} for row, value in r.orphan_samples],
                "duplicate_parent": r.duplicate_parent,
                "duplicate_samples": [{"key": key, "rows": rows} for key, rows in r.duplicate_samples],
                "empty_child": r.empty_child,
                "empty_parent": r.empty_parent,
            }
            for r in results
        ],
        "clean": all(r.clean for r in results),
    }


def main(argv: Optional[List[str]] = None) -> int:
    p = Parser(
        prog="csvref",
        description="Check that CSV keys exist where they should: referential integrity across files.",
        epilog="Examples:\n"
               "  csvref --rules rules.txt\n"
               "  csvref --rules rules.txt --samples 10 --json\n"
               "\n"
               "Rules file, one rule per line:\n"
               "  orders.csv:customer_id -> customers.csv:id\n"
               "  # comments and blank lines are ignored",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--rules", required=True, metavar="FILE", help="rules file")
    p.add_argument("--samples", type=int, default=5, metavar="N",
                   help="how many example rows to print per finding (default 5)")
    p.add_argument("--json", action="store_true", help="machine readable output")
    p.add_argument("--version", action="version", version=f"csvref {__version__}")
    args = p.parse_args(argv)

    if args.samples < 0:
        print("csvref: --samples cannot be negative", file=sys.stderr)
        return EXIT_USAGE

    try:
        rules = parse_rules(args.rules)
        results = [check_rule(rule, samples=args.samples) for rule in rules]
    except Refusal as refusal:
        print("REFUSED", file=sys.stderr)
        print(f"  {refusal.message}", file=sys.stderr)
        print("  nothing was checked, because a wrong answer here is worse than no answer",
              file=sys.stderr)
        return EXIT_REFUSED

    if args.json:
        print(json.dumps(as_json(results), indent=2, ensure_ascii=False))
    else:
        print(render(results, args.rules))

    return EXIT_CLEAN if all(r.clean for r in results) else EXIT_FINDINGS


if __name__ == "__main__":
    raise SystemExit(main())
