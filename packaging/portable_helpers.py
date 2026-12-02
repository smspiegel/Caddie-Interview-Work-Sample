"""Collect the private runtime libraries of the native PDF and OCR tools."""

from collections import deque
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


def _windows_dependencies(source: Path, prefix: Path) -> list[tuple[str, Path]]:
    import pefile

    system = Path(os.environ["SystemRoot"]) / "System32"
    search_dirs = (source.parent, prefix / "Library" / "bin", prefix / "DLLs", prefix)
    with pefile.PE(str(source), fast_load=True) as binary:
        binary.parse_data_directories(directories=[
            pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
            pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"],
        ])
        imports = [
            *getattr(binary, "DIRECTORY_ENTRY_IMPORT", ()),
            *getattr(binary, "DIRECTORY_ENTRY_DELAY_IMPORT", ()),
        ]

    dependencies = []
    for entry in imports:
        name = entry.dll.decode("ascii").lower()
        if name.startswith(("api-ms-win-", "ext-ms-win-")):
            continue
        for directory in search_dirs:
            candidate = directory / name
            if candidate.is_file():
                dependencies.append((name, candidate))
                break
        else:
            if not (system / name).is_file():
                raise RuntimeError(f"{source.name} requires {name}, which was not found")
    return dependencies


def _linux_dependencies(source: Path, prefix: Path) -> list[tuple[str, Path]]:
    result = subprocess.run(["ldd", str(source)], check=True, capture_output=True, text=True)
    dependencies = []
    for line in result.stdout.splitlines():
        name, separator, target = line.strip().partition(" => ")
        if not separator:
            continue
        if target == "not found":
            raise RuntimeError(f"{source.name} requires {name}, which was not found")
        library = Path(target.split(" (", 1)[0])
        if library.is_absolute() and library.resolve().is_relative_to(prefix):
            dependencies.append((name, library))
    return dependencies


def _copy_conda_licenses(prefix: Path, destination: Path, sources: set[Path]) -> None:
    relative_paths = {
        path.relative_to(prefix).as_posix()
        for source in sources
        for path in (source, source.resolve())
        if path.is_relative_to(prefix)
    }
    for record_path in (prefix / "conda-meta").glob("*.json"):
        record = json.loads(record_path.read_text(encoding="utf-8"))
        if relative_paths.isdisjoint(record.get("files", [])):
            continue
        package_cache = record.get("extracted_package_dir") or (record.get("link") or {}).get("source")
        if package_cache:
            licenses = Path(package_cache) / "info" / "licenses"
            if licenses.is_dir():
                shutil.copytree(licenses, destination / "licenses" / record["name"])


def collect_portable_tools(destination: Path, tools: dict[str, Path]) -> None:
    prefix = Path(os.environ["CONDA_PREFIX"]).resolve()
    dependencies_of = _windows_dependencies if sys.platform == "win32" else _linux_dependencies
    destination.mkdir(parents=True, exist_ok=True)
    pending = deque(tools.items())
    copied: dict[str, Path] = {}
    sources: set[Path] = set()
    inspected: set[Path] = set()
    while pending:
        name, source = pending.popleft()
        real_source = source.resolve()
        if name in copied:
            if copied[name] != real_source:
                raise RuntimeError(f"Conflicting copies of {name} from {copied[name]} and {source}")
            continue
        # Copy the target bytes under the loader's requested name, including ELF sonames.
        shutil.copy2(source, destination / name)
        copied[name] = real_source
        sources.add(source.absolute())
        if real_source not in inspected:
            inspected.add(real_source)
            pending.extend(dependencies_of(source, prefix))
    _copy_conda_licenses(prefix, destination, sources)
