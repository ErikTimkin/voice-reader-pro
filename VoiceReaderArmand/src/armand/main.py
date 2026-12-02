from __future__ import annotations

import sys


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "--smoke-packaged":
        from armand.smoke import run_packaged_smoke

        run_packaged_smoke()
        return

    from armand.desktop import launch_desktop

    launch_desktop()


if __name__ == "__main__":
    main()
