"""Entry point for the standalone desktop bundle."""

import os
import sys
import traceback


def launch():
    from caddie_interview.desktop.__main__ import main

    return main()


if __name__ == "__main__":
    log = os.environ.get("CLINIC_CLOSE_SMOKE_LOG")
    if log and "--smoke-test" in sys.argv:
        with open(log, "w", encoding="utf-8", buffering=1) as stream:
            sys.stderr = stream
            sys.stdout = stream
            print("Launching Clinic Close smoke test")
            try:
                status = launch()
            except Exception:
                traceback.print_exc()
                status = 1
        raise SystemExit(status)
    raise SystemExit(launch())
