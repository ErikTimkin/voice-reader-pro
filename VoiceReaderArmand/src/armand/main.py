from __future__ import annotations

import sys


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "--smoke-packaged":
        from armand.smoke import run_packaged_smoke

        try:
            run_packaged_smoke()
        except Exception:
            # The packaged smoke routine writes a full traceback to its report.
            # Return a process status even for the windowed (console=False) EXE.
            raise SystemExit(1)
        raise SystemExit(0)

    from armand.desktop import launch_desktop

    launch_desktop()


if __name__ == "__main__":
    main()
