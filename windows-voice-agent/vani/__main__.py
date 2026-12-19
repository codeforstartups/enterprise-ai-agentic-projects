"""Run Vani.

  python -m vani                 tray app (hotkey, speak, Vani acts in Chrome)
  python -m vani --text "..."    run one typed command (testing, no microphone)
  python -m vani --check         check Chrome control and the microphone, no AI key needed
  python -m vani --demo          scripted demo of the overlay and Chrome control, no AI key needed
"""
from __future__ import annotations

import argparse
import sys


def _check() -> int:
    from .browser import Browser
    from .voice import Ears, Mouth

    b = Browser()
    b.start()
    print(b.navigate("example.com"))
    print(b.state())
    b.close()
    print("Chrome control: OK\n")
    Mouth().say("Say something after the beep.", block=True)
    ears = Ears()
    ears.load()
    print(f"Speech model on {ears.device_used}. Speak now…")
    print("Heard:", repr(ears.listen(max_seconds=8)))
    return 0


def _text(command: str) -> int:
    from . import harness
    from .agent import Agent
    from .config import load_config, make_browser, resolve_models

    cfg = resolve_models(load_config())
    agent = Agent(make_browser(cfg), cfg.api_key, cfg.model, cfg.base_url, cfg.max_steps,
                  confirm=lambda q: input(f"{q} [y/N] ").strip().lower().startswith("y"),
                  confirm_risky=cfg.confirm_risky, backup=cfg.backup)
    print("Vani:", harness.run(agent, command))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(prog="vani")
    ap.add_argument("--text", help="run one typed command instead of the tray app")
    ap.add_argument("--check", action="store_true", help="check Chrome and microphone")
    ap.add_argument("--demo", action="store_true", help="scripted demo of the overlay and Chrome control")
    ap.add_argument("--wait-for-previous", action="store_true", help=argparse.SUPPRESS)  # restart from Settings
    ap.add_argument("--supervise", action="store_true", help="keep Vani running; restart her if she stops")
    args = ap.parse_args()
    if args.supervise:
        from .supervisor import main as supervise
        return supervise()
    if args.wait_for_previous:
        import time
        time.sleep(2.5)
    if args.demo:
        from .demo import main as demo_main
        return demo_main()
    if args.check:
        return _check()
    if args.text:
        return _text(args.text)
    from .app import main as tray_main
    return tray_main()


if __name__ == "__main__":
    sys.exit(main())
