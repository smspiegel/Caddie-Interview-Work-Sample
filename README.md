# Clinic Close

Clinic Close is a local desktop app for reviewing a veterinary clinic’s month-end evidence and exporting a workbook and PDF report.

## Download

- [macOS · Apple Silicon](https://github.com/smspiegel/Caddie-Interview-Work-Sample/releases/download/v0.1.0/Clinic-Close-macos-arm64.zip)
- [Windows 11 · x64](https://github.com/smspiegel/Caddie-Interview-Work-Sample/releases/download/v0.1.0/Clinic-Close-windows-x64.zip)
- [Linux · x86-64](https://github.com/smspiegel/Caddie-Interview-Work-Sample/releases/download/v0.1.0/Clinic-Close-linux-x86_64.tar.gz)

Extract the full archive. Open **Clinic Close.app** on macOS, **Clinic Close.exe** on Windows, or **Clinic Close** from the extracted folder on Linux. Keep the extracted files together on Windows and Linux.

To try the sample, create a workspace, use clinic ID `lakeshore` and close month `2026-09`, then choose the `September_2026_Lakeshore` folder on Documents and run checks.

All names, organizations, accounts, and addresses in the sample packet are fictional and were created for a hiring exercise.

## Case materials

See [`September_2026_Lakeshore/README.txt`](September_2026_Lakeshore/README.txt) for a guide to the source documents.

## Local setup

Install Python 3.14 through uv and sync the locked dependencies. The CLI uses openpyxl and ReportLab. Install the desktop extra only when working on the Qt app.

```sh
uv python install 3.14
uv sync --locked
# Optional Qt dependencies
uv sync --locked --extra desktop
```

Install Poppler and Tesseract with English language data. On macOS with Homebrew, run `brew install poppler tesseract`. Put `pdftotext`, `pdftoppm`, and `tesseract` on your PATH. Run `tesseract --list-langs` and check that it lists `eng`. After setup, run the installed CLI directly or use `uv run --offline --locked` to keep uv offline.

## Close walkthrough

Once the intake, bank, spend, workspace, and export modules are available, run the September close from the repository root. The command reads the original packet and saves a draft in a local SQLite workspace.

```sh
uv run --offline --locked caddie-interview run September_2026_Lakeshore \
  --workspace close.sqlite --clinic lakeshore --period 2026-09
uv run --offline --locked caddie-interview review \
  --workspace close.sqlite --clinic lakeshore --period 2026-09
```

Use the item or exception ID shown in review to add a file. The checks run again and save a new draft revision.

For bank evidence, attach the complete statement for the same account and month, including every page. If only page 3 arrives, request a full copy. The CLI rejects single-page supplements to an existing statement.

```sh
uv run --offline --locked caddie-interview attach ITEM_ID /path/to/evidence.pdf \
  --workspace close.sqlite --clinic lakeshore --period 2026-09
```

Review the remaining claims and repeat `--acknowledge` for each open exception. Omit it when the close has no open exceptions. Copy the revision ID printed by finalization if you plan to retrieve that revision later.

```sh
uv run --offline --locked caddie-interview finalize \
  --workspace close.sqlite --clinic lakeshore --period 2026-09 \
  --reviewer Dana --acknowledge EXCEPTION_ID
uv run --offline --locked caddie-interview export reports \
  --workspace close.sqlite --clinic lakeshore --period 2026-09
```

Export defaults to the latest revision. Use `--revision REVISION_ID` for an earlier saved close. Each revision writes its workbook and PDF to a separate subfolder of the export destination.

```sh
uv run --offline --locked caddie-interview backup close-backup.sqlite --workspace close.sqlite
uv run --offline --locked caddie-interview restore close-backup.sqlite close-restored.sqlite
uv run --offline --locked pytest tests
```
