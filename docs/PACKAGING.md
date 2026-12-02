# Standalone desktop packages

Clinic Close is packaged separately for Apple Silicon, Windows 11 x64, and Linux x86-64. Each archive contains the app, Python, Qt, and the PDF and OCR tools used by intake. The archives contain no clinic packet or workspace. Windows and Linux users should extract the entire archive and keep the runtime files beside the launcher.

On Apple Silicon, install Poppler and Tesseract with Homebrew, create the locked desktop environment with `uv sync --locked --extra desktop`, and install PyInstaller with `uv pip install pyinstaller==6.22.3`. Build with `uv run --no-sync python packaging/build.py`. The app uses an ad hoc signature and has no Developer ID signature or notarization.

Windows and Linux build on separate GitHub-hosted runners. The native packaging workflow runs on pushes to `build/clinic-close-packages`, smoke-tests the launch and bundled helpers, and uploads one archive per runner. The Linux build targets the Ubuntu 22.04 system library baseline.

Pass `--smoke-packet /path/to/packet` to the build script to test import and export in a disposable local workspace. The packet and generated files stay outside the archive.
