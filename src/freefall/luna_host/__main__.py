"""CLI entrypoint for L.U.N.A. Windows OS host: python -m freefall.luna_host."""

from __future__ import annotations

import argparse
import asyncio
import os
import signal

from .client import LunaHost


def main() -> None:
    p = argparse.ArgumentParser(description="L.U.N.A. native Windows OS host")
    p.add_argument("--brain", default="ws://127.0.0.1:8765/v1/session")
    p.add_argument("--ui-port", type=int, default=8766)
    p.add_argument("--mode", default="guide", choices=["dry-run", "background", "drive", "guide"])
    p.add_argument("--speed", default="balanced", choices=["deliberate", "balanced", "fast"])
    p.add_argument("--no-drive-consent", action="store_true")
    p.add_argument("--no-confirmations", action="store_true")
    p.add_argument("--no-hooks", action="store_true")
    p.add_argument("--no-capture", action="store_true")
    args = p.parse_args()

    owner_token = os.environ.pop("FREEFALL_OWNER_TOKEN", None)
    ui_token = os.environ.pop("LUNA_UI_TOKEN", None)

    host = LunaHost(
        brain_url=args.brain,
        ui_port=args.ui_port,
        owner_token=owner_token,
        ui_token=ui_token,
        mode=args.mode,
        speed=args.speed,
        drive_consent=not args.no_drive_consent,
        confirmations=not args.no_confirmations,
        enable_hooks=not args.no_hooks,
        enable_capture=not args.no_capture,
    )

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, host.stop)
        except NotImplementedError:
            pass
    try:
        loop.run_until_complete(host.run())
    except KeyboardInterrupt:
        host.stop()
    finally:
        loop.close()


if __name__ == "__main__":
    main()
