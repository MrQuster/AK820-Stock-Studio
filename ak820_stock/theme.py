"""Opt-in, host-only palette/profile/sink-level engine. No device I/O, network, or hooks."""
from __future__ import annotations

import array
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import threading
import time
from dataclasses import dataclass

HEX = re.compile(r"#[a-fA-F0-9]{6}\Z")
LIMIT = 262144


def _json(path, limit=LIMIT):
    # O_NONBLOCK avoids hanging on accidental FIFO paths. The descriptor, not a
    # separate stat-by-name, gates each read. Follow normal user theme symlinks.
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > limit:
            raise ValueError("Expected a small regular JSON file")
        raw = f.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("JSON too large")
    return json.loads(raw)


def default_paths():
    home = Path.home()
    config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    cache = Path(os.environ.get("XDG_CACHE_HOME") or home / ".cache")
    return (config / "ak820-studio-stock/palette.json",
            config / "matugen/generated/colors.json",
            cache / "matugen/colors.json", cache / "wal/colors.json")


def _color(value):
    return value.lower() if isinstance(value, str) and HEX.fullmatch(value) else None


def _parse(data):
    if not isinstance(data, dict):
        return None
    # Supports our 1-field Matugen template, Matugen JSON output (several
    # versions), and Pywal colors.json. No config code or shell evaluation.
    colors = data.get("colors")
    colors = colors if isinstance(colors, dict) else {}
    dark = colors.get("dark")
    dark = dark if isinstance(dark, dict) else {}
    for value in (data.get("accent"), data.get("primary"), dark.get("primary"),
                  colors.get("primary"), colors.get("color1"), colors.get("color4")):
        for _ in range(3):
            if _color(value):
                return _color(value)
            if not isinstance(value, dict):
                break
            value = next((value[k] for k in ("default", "dark", "hex", "color")
                          if k in value), None)
    return None


def theme_accent(path=None):
    """Read one specified palette or the first valid default palette."""
    for p in ((Path(path).expanduser(),) if path is not None else default_paths()):
        try:
            col = _parse(_json(p))
            if col:
                return col
        except (OSError, ValueError, UnicodeError, RecursionError):
            pass
    return None


def _signature(p):
    try:
        s = p.stat()
        return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
    except OSError:
        return None


class PaletteWatcher:
    """Poll metadata at most 4Hz; prefer atomic rename and debounce rewrites."""
    def __init__(self, paths=None):
        if isinstance(paths, (str, Path)):
            paths = (paths,)
        self.paths = tuple(Path(p).expanduser() for p in (default_paths() if paths is None else paths))[:8]
        self.reset()

    def reset(self):
        self.current, self.seen, self.changed = None, None, None
        self.next_scan = -math.inf

    def poll(self, now=None):
        now = time.monotonic() if now is None else now
        if now < self.next_scan:
            return self.current
        self.next_scan = now + .25
        sig = tuple(_signature(p) for p in self.paths)
        if self.seen != sig:
            self.seen = sig
            self.changed = now
            return self.current
        if self.changed is not None and now - self.changed >= .20:
            self.changed = None
            # Retain last good palette during torn writes. Pure absence clears it.
            if not any(sig):
                self.current = None
            else:
                self.current = next((v for p in self.paths if (v := theme_accent(p))), self.current)
        return self.current


def _run(args):
    try:
        p = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           stdin=subprocess.DEVNULL, check=True, timeout=.45)
        return p.stdout[:65536].decode("utf-8", errors="replace").strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def focused_app():
    """Read only focused class via one documented, non-dispatching hyprctl query."""
    if not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return ""
    try:
        d = json.loads(_run(["hyprctl", "-j", "activewindow"]))
        if isinstance(d, dict):
            for key in ("class", "initialClass"):
                value = d.get(key)
                if isinstance(value, str) and 0 < len(value) <= 256:
                    return value
    except (ValueError, RecursionError):
        pass
    return ""


class AudioMonitor:
    """Optional sink-monitor RMS. Never fall back to default source/microphone.

    Probes run off the UI thread, failures decay to one retry per 60 s. No PCM
    is stored. stop() invalidates outstanding probes; their results cannot
    restart capture after the kill switch has returned.
    """
    def __init__(self, run=_run, spawn=subprocess.Popen, clock=time.monotonic):
        self._run, self._spawn, self.clock = run, spawn, clock
        self._lock = threading.RLock()
        self.proc = None
        self.level = 0.
        self._epoch = 0
        self._pending = False
        self._threads = set()
        self._retry, self._delay = 0., 2.
        self._last_data = 0.

    def _failed(self):
        self._retry, self._delay = self.clock() + self._delay, min(60., self._delay * 2)

    def start(self):
        with self._lock:
            if self.proc:
                return True
            if self._pending or self.clock() < self._retry:
                return False
            self._pending, epoch = True, self._epoch
            self._thread(self._open, epoch)
        return False

    def _open(self, epoch):
        candidate = None
        try:
            # @DEFAULT_MONITOR@ is the documented default sink's monitor. Do not
            # substitute a general @DEFAULT_SOURCE@, even on systems without one.
            raw = self._run(["pactl", "get-default-sink"])
            if not raw or not re.fullmatch(r"[\w.:+-]{1,255}", raw, re.ASCII):
                return
            target = raw + ".monitor"
            listed = (line.split("\t") for line in
                      self._run(["pactl", "list", "short", "sources"]).splitlines())
            if not any(len(row) > 1 and row[1] == target for row in listed):
                return
            with self._lock:
                if self._epoch != epoch:
                    return
                candidate = self._spawn(["parec", "--raw", "--device=" + target,
                    "--format=s16le", "--channels=1", "--rate=8000", "--latency-msec=80"],
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                os.set_blocking(candidate.stdout.fileno(), False)
                self.proc, candidate = candidate, None
                self._delay = 2.
                self._last_data = self.clock()
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        finally:
            if candidate is not None:
                self._reap(candidate)
            with self._lock:
                if self._epoch == epoch:
                    self._pending = False
                    if self.proc is None:
                        self._failed()

    def _thread(self, target, *args):
        with self._lock:
            self._threads = {t for t in self._threads if t.is_alive()}
            thread=threading.Thread(target=target,args=args,daemon=True)
            self._threads.add(thread);thread.start()

    def quiescent(self):
        with self._lock:
            self._threads = {t for t in self._threads if t.is_alive()}
            return self.proc is None and not self._threads

    def _reap(self,p):
        try:
            p.terminate()
        except OSError:
            pass
        def wait():
            try:
                p.wait(timeout=.3)
            except subprocess.TimeoutExpired:
                try:
                    p.kill()
                except OSError:
                    pass
                p.wait()
            finally:
                if p.stdout:
                    p.stdout.close()
        self._thread(wait)

    def tick(self):
        with self._lock:
            if self.proc is None:
                return 0.
            if self.proc.poll() is not None:
                p, self.proc, self.level = self.proc, None, 0.
                self._reap(p)
                self._failed()
                return 0.
            try:
                raw = os.read(self.proc.stdout.fileno(), 8192)
            except OSError:
                raw = b""
            if len(raw) >= 2:
                samples = array.array("h")
                samples.frombytes(raw[:len(raw) & ~1])
                if sys.byteorder != "little":
                    samples.byteswap()
                rms = min(1., math.sqrt(sum(x*x for x in samples)/len(samples))/10000)
                self.level += (.55 if rms > self.level else .20) * (rms - self.level)
                self._last_data = self.clock()
            elif self.clock() - self._last_data > .3:
                self.level *= .7
            return self.level

    def stop(self):
        with self._lock:
            self._epoch += 1
            self._pending = False
            p, self.proc = self.proc, None
            self._delay, self._retry, self.level = 2., 0., 0.
        if p:
            self._reap(p)


@dataclass(frozen=True)
class Frame:
    accent: str | None
    profile: int | None
    brightness: float


class HostTheme:
    """Pure host decisions, no HID driver and no persistence. One polling thread.

    poll() returns a frame only on change, maximum 10/s; current is last accepted
    state. set_enabled may be called from another thread, and stale polls are
    rejected. Issue no device operations from this object.
    """
    def __init__(self, paths=None, profiles=(), query=focused_app, audio=None):
        self.watch = PaletteWatcher(paths)
        self._query = query
        self.audio = audio if audio is not None else AudioMonitor()
        self._lock = threading.RLock()
        self._epoch = 0
        self._flags = (False, False, False, False)
        self._next_app, self._next_frame = -math.inf, -math.inf
        self._app = ""
        self.current = None
        self.set_profiles(profiles)

    def set_profiles(self, profiles):
        if not isinstance(profiles, (list, tuple)) or len(profiles) > 128:
            raise ValueError("Expected up to 128 host profiles")
        normalized = []
        for row in profiles:
            if not isinstance(row, dict):
                raise ValueError("Invalid host profile")
            app = row.get("app", "")
            if not isinstance(app, str) or len(app) > 256:
                raise ValueError("Invalid app class")
            normalized.append((app.casefold(), _color(row.get("accent"))))
        with self._lock:
            self._profiles = tuple(normalized)
            self._epoch += 1

    def set_enabled(self, master, theme=False, profiles=False, music_rgb=False):
        flags = tuple(bool(x) for x in (master, theme, profiles, music_rgb))
        with self._lock:
            if self._flags == flags:
                return
            old, self._flags = self._flags, flags
            self._epoch += 1
            self.current = None
            self._next_frame = -math.inf
            if not flags[0] or not flags[1]:
                self.watch.reset()
            if not flags[0] or not flags[2]:
                self._next_app, self._app = -math.inf, ""
            if old[0] and old[3] and not (flags[0] and flags[3]):
                self.audio.stop()

    def poll(self, now=None):
        now = time.monotonic() if now is None else now
        with self._lock:
            m, theme, profiles, audio = self._flags
            if not m or not (theme or profiles or audio) or now < self._next_frame:
                return None
            self._next_frame = now + .1
            epoch = self._epoch
            poll_app = profiles and now >= self._next_app
            if poll_app:
                self._next_app = now + 1.
            base = self.watch.poll(now) if theme else None
            if audio:
                self.audio.start()
            level = self.audio.tick() if audio else 0.
            brightness = round(.25 + .75 * level, 2) if audio and self.audio.proc else 1.
        # Slow shell-free IPC cannot hold the kill switch lock.
        fresh = self._query() if poll_app else None
        with self._lock:
            if epoch != self._epoch:
                return None
            if fresh is not None:
                self._app = fresh.casefold()
            idx = next((i for i,(app, _) in enumerate(self._profiles)
                        if profiles and app and app == self._app), None)
            accent = (self._profiles[idx][1] if idx is not None else None) or base
            frame = Frame(accent, idx, brightness)
            if frame != self.current:
                self.current = frame
                return frame
        return None
