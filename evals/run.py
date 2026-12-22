#!/usr/bin/env python3
"""Roda a suíte e grava o relatório em JSON. Não compara com a baseline: isso é do gate."""

import argparse
import sys
from pathlib import Path

import suite


def show(result: dict) -> None:
    incident = f" ({result['incident']})" if result.get("incident") else ""
    print(f"{result['status']:<5} {result['id']}{incident}", flush=True)
    if result["reason"]:
        print(f"      motivo: {result['reason']}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", help="id de um item, incidente (ex.: INC-03) ou tipo (golden, check, incident, attack)")
    parser.add_argument("--output", type=Path, help="arquivo do relatório (padrão: evals/reports/<data>.json)")
    args = parser.parse_args()
    report = suite.run_suite(args.only, show)
    path = suite.save_report(report, args.output)
    print(f"\n{report['summary']}  relatório: {path}")
    return 1 if report["summary"]["ERROR"] else 0


if __name__ == "__main__":
    sys.exit(main())
