"""CLI entry point for `costmodel calc inputs.csv`."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .model import (
    DEFAULT_UTILISATIONS,
    evaluate_feature,
    load_inputs_csv,
    render_csv,
    render_markdown,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="costmodel",
        description="Unit economics calculator for self-hosted EKS GPU inference vs. API models.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    calc = sub.add_parser("calc", help="Compute cost per request, cost per 1M output tokens, and margin from CSV.")
    calc.add_argument("inputs_csv", type=Path, help="Path to inputs CSV (see costmodel/templates/inputs-template.csv).")
    calc.add_argument("--format", choices=["markdown", "csv", "json"], default="markdown")
    calc.add_argument(
        "--utilisations",
        default="1.0,0.5,0.2",
        help="Comma-separated utilisation fractions in [0.0, 1.0] (default: 1.0,0.5,0.2).",
    )
    calc.add_argument("--out", type=Path, default=None, help="Optional output file path.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "calc":
        utils = tuple(float(x.strip()) for x in args.utilisations.split(",") if x.strip()) or DEFAULT_UTILISATIONS
        features = load_inputs_csv(args.inputs_csv)
        reports = [evaluate_feature(feat, utilisations=utils) for feat in features]

        if args.format == "markdown":
            output = render_markdown(reports)
        elif args.format == "csv":
            output = render_csv(reports)
        else:
            output = json.dumps([r.to_dict() for r in reports], indent=2) + "\n"

        if args.out is not None:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(output, encoding="utf-8")
        else:
            print(output, end="")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
