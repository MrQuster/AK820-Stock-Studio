"""Optional local preview service; never opens a keyboard or USB device."""
from __future__ import annotations

import argparse
import json
import os
import signal
import threading
from dataclasses import asdict
from pathlib import Path

from .theme import HostTheme, _json


def settings(path):
    data = _json(path)
    if not isinstance(data, dict):
        raise ValueError("config must be a JSON object")
    flags = tuple(data.get(key, False) for key in ("master", "theme", "profiles_enabled", "music_rgb"))
    if any(type(x) is not bool for x in flags):
        raise ValueError("feature flags must be booleans")
    paths = data.get("palette_paths")
    if paths is not None and (not isinstance(paths, list) or len(paths) > 8 or any(
            not isinstance(p, str) or not p or len(p) > 4096 for p in paths)):
        raise ValueError("palette_paths: up to 8 local paths")
    return flags, paths, data.get("profiles", [])


def main(argv=None):
    cfg = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home()/".config")/"ak820-studio-stock"/"theme.json"
    parser = argparse.ArgumentParser(description="AK820 host-only theme status preview (no USB)")
    parser.add_argument("--config", default=cfg, type=Path)
    args = parser.parse_args(argv)
    try:
        flags, paths, profiles = settings(args.config)
        engine = HostTheme(paths=paths, profiles=profiles)
    except (ValueError, OSError, UnicodeError, RecursionError) as e:
        parser.error(f"invalid/missing config, staying off: {e}")
    stop = threading.Event()
    def quit_now(*_):
        stop.set()
        engine.set_enabled(False)
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGUSR1):
        signal.signal(sig, quit_now)
    print("AK820 preview only; no device is opened.", flush=True)
    engine.set_enabled(*flags)
    try:
        while not stop.is_set():
            result = engine.poll()
            if result is not None and not stop.is_set():
                print(json.dumps(asdict(result), separators=(",", ":")), flush=True)
            stop.wait(.1)
    finally:
        engine.set_enabled(False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
