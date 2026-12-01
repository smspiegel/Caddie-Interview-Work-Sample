"""Command-line entry point for the clinic close."""

import argparse
from pathlib import Path
import sqlite3
import sys

from .contracts import CloseSnapshot, Scope
from .coordinator import Coordinator


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run and review a local clinic close.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("run", "review", "attach", "finalize", "export"):
        command = commands.add_parser(name)
        command.add_argument("--workspace", required=True, type=Path)
        command.add_argument("--clinic", required=True)
        command.add_argument("--period", required=True, metavar="YYYY-MM")
    commands.choices["run"].add_argument("folder", type=Path)
    commands.choices["attach"].add_argument("item_id")
    commands.choices["attach"].add_argument("file", type=Path)
    commands.choices["finalize"].add_argument("--reviewer", required=True)
    commands.choices["finalize"].add_argument("--acknowledge", action="append", default=[], metavar="EXCEPTION_ID")
    commands.choices["export"].add_argument("destination", type=Path)
    commands.choices["export"].add_argument("--revision")
    backup = commands.add_parser("backup")
    backup.add_argument("--workspace", required=True, type=Path)
    backup.add_argument("destination", type=Path)
    restore = commands.add_parser("restore")
    restore.add_argument("backup", type=Path)
    restore.add_argument("destination", type=Path)
    args = parser.parse_args(argv)

    try:
        if args.command == "restore":
            Coordinator.restore(args.backup, args.destination)
            print(args.destination)
            return 0

        from .workspace import Workspace

        coordinator = Coordinator(Workspace(args.workspace))
        if args.command == "backup":
            coordinator.backup(args.destination)
            print(args.destination)
            return 0

        scope = Scope(args.clinic, args.period)
        match args.command:
            case "run":
                snapshot = coordinator.run(args.folder, scope)
            case "review":
                snapshot = coordinator.review(scope)
            case "attach":
                snapshot = coordinator.attach_evidence(scope, args.item_id, args.file)
            case "finalize":
                snapshot = coordinator.finalize(scope, args.reviewer, tuple(args.acknowledge))
            case "export":
                revision = args.revision or coordinator.review(scope).revision_id
                paths = coordinator.export(scope, revision, args.destination)
                print(paths.workbook)
                print(paths.pdf)
                return 0
        _print_review(snapshot)
        return 0
    except (ValueError, OSError, LookupError, sqlite3.Error, ModuleNotFoundError) as error:
        print(f"caddie-interview: {error}", file=sys.stderr)
        return 1


def _print_review(snapshot: CloseSnapshot) -> None:
    print(f"{snapshot.scope.clinic_id} {snapshot.scope.period} | {snapshot.revision_id} | {snapshot.state}")
    for issue in snapshot.exceptions:
        print(f"  {issue.id} ({issue.subject_id})  {issue.message}")
    for figure in snapshot.report_figures:
        value = "unknown" if figure.value is None else f"{figure.value} cents"
        print(f"  {figure.label}  {value} ({figure.status})")
        if figure.reason:
            print(f"    {figure.reason}")
