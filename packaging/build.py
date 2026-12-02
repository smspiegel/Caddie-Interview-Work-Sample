"""Build a standalone Clinic Close archive on the target operating system."""

import argparse
import os
import re
import shutil
import subprocess
import sys
from collections import deque
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "src" / "caddie_interview" / "desktop" / "ui_kit"


def run(*command, env=None, timeout=None):
    subprocess.run([str(part) for part in command], check=True, env=env, timeout=timeout)


def output(*command):
    return subprocess.check_output([str(part) for part in command], text=True)


def mac_dependencies(path):
    return [line.strip().split(" (compatibility version", 1)[0]
            for line in output("otool", "-L", path).splitlines()[1:]]


def collect_mac_tools(destination, tools):
    pending = deque((name, path.resolve()) for name, path in tools.items())
    known = {}
    while pending:
        name, source = pending.popleft()
        if name in known:
            if known[name] != source:
                raise ValueError(f"Conflicting native libraries named {name}")
            continue
        known[name] = source
        target = destination / name
        shutil.copy2(source, target)
        changes = []
        for dependency in mac_dependencies(source):
            if dependency.startswith(("/usr/lib/", "/System/Library/")):
                continue
            dep_name = Path(dependency).name
            if dependency.startswith("@rpath/"):
                anchors = re.findall(r"^\s*path (.*) \(offset \d+\)$", output("otool", "-l", source), re.M)
                directories = [anchor.replace("@loader_path", str(source.parent))
                               .replace("@executable_path", str(source.parent)) for anchor in anchors]
                candidates = [Path(directory) / dependency.removeprefix("@rpath/") for directory in directories]
                candidates.extend((source.parent / dep_name, source.parent.parent / "lib" / dep_name))
                found = next((candidate.resolve() for candidate in candidates if candidate.is_file()), None)
                if found is None:
                    raise FileNotFoundError(f"Cannot resolve {dependency} from {source}")
            else:
                expanded = dependency.replace("@loader_path", str(source.parent))
                found = Path(expanded.replace("@executable_path", str(source.parent))).resolve()
            if found == source:
                continue
            pending.append((dep_name, found))
            changes.extend(("-change", dependency, f"@loader_path/{dep_name}"))
        if name.endswith(".dylib"):
            changes.extend(("-id", f"@loader_path/{name}"))
        if changes:
            run("install_name_tool", *changes, target)
        # Apple Silicon requires a local signature after Mach-O load commands change.
        run("codesign", "--force", "--sign", "-", target)
    return tuple(known.values())


def tool_paths():
    suffix = ".exe" if sys.platform == "win32" else ""
    tools = {}
    for base in ("pdftotext", "pdftoppm", "tesseract"):
        name = base + suffix
        path = shutil.which(name)
        if path is None:
            raise FileNotFoundError(f"Put {name} on PATH before building.")
        tools[name] = Path(path).resolve()
    return tools


def training_data(tesseract):
    candidates = [Path(os.environ["TESSDATA_PREFIX"])] if os.environ.get("TESSDATA_PREFIX") else []
    if prefix := os.environ.get("CONDA_PREFIX"):
        candidates.extend((Path(prefix) / "share/tessdata", Path(prefix) / "Library/share/tessdata"))
    candidates.append(tesseract.parent.parent / "share/tessdata")
    response = output(tesseract, "--list-langs")
    if match := re.search(r'List of available languages in "([^"]+)"', response):
        candidates.append(Path(match[1]))
    directory = next((path for path in candidates if (path / "eng.traineddata").is_file()), None)
    if directory is None:
        raise FileNotFoundError("English Tesseract data could not be located.")
    return directory


def bundle_notices(destination, sources):
    notices = destination / "notices"
    notices.mkdir(exist_ok=True)
    for source in sources:
        prefix = source.parent.parent
        for name in ("LICENSE", "LICENSE.txt", "LICENSE.md", "COPYING", "COPYING.txt"):
            file = prefix / name
            if file.is_file():
                shutil.copy2(file, notices / f"{prefix.parent.name}-{prefix.name}-{name}")
    if conda := os.environ.get("CONDA_PREFIX"):
        licenses = Path(conda) / "share/licenses"
        if licenses.is_dir():
            shutil.copytree(licenses, notices / "conda-forge", dirs_exist_ok=True)


def package(destination, packet=None):
    destination.mkdir(parents=True, exist_ok=True)
    mac = sys.platform == "darwin"
    windows = sys.platform == "win32"
    tools = tool_paths()
    tessdata = training_data(next(path for name, path in tools.items() if name.startswith("tesseract")))
    with TemporaryDirectory(prefix="clinic-close-bundle-") as temp:
        work = Path(temp)
        dist = work / "dist"
        command = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--onedir", "--name", "Clinic Close",
                   "--specpath", work, "--workpath", work / "build", "--distpath", dist,
                   "--paths", ROOT / "src", "--add-data", f"{UI / 'fonts'}:caddie_interview/desktop/ui_kit/fonts",
                   "--add-data", f"{UI / 'icons'}:caddie_interview/desktop/ui_kit/icons"]
        if mac or windows:
            command.append("--windowed")
        if mac:
            command.extend(("--target-architecture", "arm64", "--osx-bundle-identifier", "org.clinicclose.desktop"))
        build_env = {**os.environ, "PYINSTALLER_CONFIG_DIR": str(work / "pyinstaller-config")}
        if windows and (conda_prefix := os.environ.get("CONDA_PREFIX")):
            # Keep Conda's MSVC runtime out of Qt's build-time DLL discovery.
            prefix = Path(conda_prefix).resolve()
            build_env["PATH"] = os.pathsep.join(
                entry for entry in os.environ["PATH"].split(os.pathsep)
                if entry and not Path(entry).resolve().is_relative_to(prefix)
            )
        run(*command, ROOT / "packaging" / "entry.py", env=build_env)

        app = dist / ("Clinic Close.app" if mac else "Clinic Close")
        runtime = app / ("Contents/Resources" if mac else "_internal")
        executable = app / ("Contents/MacOS/Clinic Close" if mac else "Clinic Close.exe" if windows else "Clinic Close")
        print("Bundling PDF and OCR tools", flush=True)
        helpers = runtime / "ocr"
        helpers.mkdir()
        if mac:
            sources = collect_mac_tools(helpers, tools)
        else:
            from portable_helpers import collect_portable_tools
            collect_portable_tools(helpers, tools)
            sources = tuple(tools.values())
        data = helpers / "tessdata"
        data.mkdir()
        for language in ("eng", "osd"):
            candidate = tessdata / f"{language}.traineddata"
            if candidate.is_file():
                shutil.copy2(candidate, data)
        bundle_notices(helpers, sources)
        if mac:
            run("codesign", "--force", "--sign", "-", app)
            run("codesign", "--verify", "--deep", "--strict", app)

        # Test helpers with the host's Python, Homebrew, and Conda paths removed.
        env = {key: value for key, value in os.environ.items()
               if key not in {"PYTHONPATH", "PYTHONHOME", "CONDA_PREFIX", "TESSDATA_PREFIX", "LD_LIBRARY_PATH",
                              "DYLD_LIBRARY_PATH", "DYLD_FALLBACK_LIBRARY_PATH"}}
        env["PATH"] = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32") if windows else "/usr/bin:/bin"
        env["QT_QPA_PLATFORM"] = "offscreen"
        smoke = [executable, "--smoke-test"]
        if packet:
            smoke.extend(("--smoke-packet", packet))
        print("Smoke-testing the packaged launcher and its bundled tools", flush=True)
        log = work / "smoke.log"
        env["CLINIC_CLOSE_SMOKE_LOG"] = str(log)
        try:
            run(*smoke, env=env, timeout=180 if packet else 60)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            if log.is_file():
                print(log.read_text(encoding="utf-8"), file=sys.stderr, flush=True)
            raise

        print("Creating the distribution archive", flush=True)

        if mac:
            archive = destination / "Clinic-Close-macos-arm64.zip"
            run("ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", app, archive)
        else:
            name = "Clinic-Close-windows-x64" if windows else "Clinic-Close-linux-x86_64"
            archive = Path(shutil.make_archive(str(destination / name), "zip" if windows else "gztar",
                                               root_dir=dist, base_dir=app.name))
        return archive


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist" / "packages")
    parser.add_argument("--smoke-packet", type=Path, help="Run import and export on a packet without retaining the data.")
    options = parser.parse_args()
    print(package(options.output.resolve(), options.smoke_packet.resolve() if options.smoke_packet else None))
