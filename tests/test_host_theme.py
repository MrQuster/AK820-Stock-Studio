import importlib
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest import mock

# Both integrated and source-tree QA; no hardware needed.
try:
    from ak820_stock import theme
    from ak820_stock.theme_service import settings
except ImportError:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    theme = importlib.import_module("theme.theme")
    settings = importlib.import_module("theme.theme_service").settings


class HostThemeTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.p = Path(self.d.name, "p.json")

    def put(self, data):
        self.p.write_text(json.dumps(data), encoding="utf-8")

    def test_matugen_pywal_and_invalid(self):
        cases = [
            ({"accent": "#AABBcc"}, "#aabbcc"),
            ({"colors":{"primary":{"default":{"hex":"#ABCDEF"}}}}, "#abcdef"),
            ({"colors":{"dark":{"primary":"#123456"}}}, "#123456"),
            ({"colors":{"color1":"#987654"}}, "#987654"),
            ({"primary":{"color":"#444444"}}, "#444444"),
            ({"accent":"#abc"}, None),
            ({"colors":[{"color1":"#001122"}]}, None),
            ({"accent":"$(touch THIS_SHOULD_NOT_RUN)"}, None),
        ]
        for payload, want in cases:
            with self.subTest(payload=payload):
                self.put(payload)
                self.assertEqual(theme.theme_accent(self.p), want)

    def test_fifo_directory_and_oversize_rejected(self):
        self.assertIsNone(theme.theme_accent(self.d.name))
        os.mkfifo(self.p)
        self.assertIsNone(theme.theme_accent(self.p))
        self.p.unlink()
        self.p.write_bytes(b" " * (theme.LIMIT+1))
        self.assertIsNone(theme.theme_accent(self.p))

    def test_watch_atomic_replace_debounce_and_missing(self):
        w = theme.PaletteWatcher([self.p])
        self.put({"accent":"#101010"})
        self.assertIsNone(w.poll(0))
        self.assertIsNone(w.poll(.1))
        self.assertEqual(w.poll(.26), "#101010")
        t = self.p.with_suffix(".new")
        t.write_text('{"accent":"#222222"}')
        os.replace(t, self.p)
        self.assertEqual(w.poll(.52), "#101010")
        self.assertEqual(w.poll(.8), "#222222")
        self.p.write_text("{")
        self.assertEqual(w.poll(1.1), "#222222")
        self.assertEqual(w.poll(1.4), "#222222")
        self.p.unlink()
        self.assertEqual(w.poll(2.), "#222222")
        self.assertIsNone(w.poll(2.3))

    def test_path_priority_and_xdg(self):
        q = self.p.with_name("other.json")
        q.write_text('{"primary":"#223344"}')
        self.put({"accent": "#112233"})
        w = theme.PaletteWatcher([self.p,q]); w.poll(0)
        self.assertEqual(w.poll(.5), "#112233")
        with mock.patch.dict(os.environ,{"XDG_CONFIG_HOME":self.d.name,"XDG_CACHE_HOME":self.d.name}):
            self.assertEqual(theme.default_paths()[0], Path(self.d.name,"ak820-studio-stock","palette.json"))

    def test_focused_only_hyprland(self):
        with mock.patch.dict(os.environ,{"HYPRLAND_INSTANCE_SIGNATURE":""}), mock.patch.object(theme,"_run") as run:
            self.assertEqual(theme.focused_app(), "")
            run.assert_not_called()
        with mock.patch.dict(os.environ,{"HYPRLAND_INSTANCE_SIGNATURE":"test"}), mock.patch.object(theme,"_run",return_value='{"title":"secret","class":"kitty"}') as run:
            self.assertEqual(theme.focused_app(), "kitty")
            run.assert_called_once_with(["hyprctl","-j","activewindow"])

    def test_gates_nor_io_by_default(self):
        audio = mock.Mock()
        query = mock.Mock(return_value="kitty")
        h = theme.HostTheme(paths=[self.p], profiles=[{"app":"kitty"}], query=query, audio=audio)
        with mock.patch.object(h.watch, "poll") as watch:
            self.assertIsNone(h.poll(0))
            h.set_enabled(True,False,False,False)
            self.assertIsNone(h.poll(1))
            query.assert_not_called(); audio.start.assert_not_called(); watch.assert_not_called()
            h.set_enabled(True,False,True,False)
            self.assertEqual(h.poll(2).profile, 0)
            query.assert_called_once(); audio.start.assert_not_called(); watch.assert_not_called()

    def test_no_duplicate_frames_and_bounded_polling(self):
        self.put({"accent":"#112233"})
        query=mock.Mock(return_value="KITTY")
        h=theme.HostTheme([self.p], [{"app":"kitty","accent":"#aa3300"}],query=query)
        h.set_enabled(True,True,True,False)
        f=h.poll(0)
        self.assertEqual(f,theme.Frame("#aa3300",0,1))
        for i in range(1,100):
            self.assertIsNone(h.poll(i/100))
        self.assertEqual(query.call_count,1)
        query.return_value="else"
        self.assertEqual(h.poll(1.2), theme.Frame("#112233",None,1))
        self.assertEqual(query.call_count,2)
        h.set_enabled(False)
        self.assertIsNone(h.current)
        self.assertIsNone(h.poll(1000))

    def test_disabling_master_invalidates_inflight_profile(self):
        entered, done = threading.Event(), threading.Event()
        def q():
            entered.set(); done.wait(1); return "kitty"
        h=theme.HostTheme([], [{"app":"kitty","accent":"#223344"}],query=q)
        h.set_enabled(True,False,True,False)
        result=[]
        t=threading.Thread(target=lambda: result.append(h.poll(0))); t.start()
        self.assertTrue(entered.wait(1))
        h.set_enabled(False)
        self.assertIsNone(h.current)
        done.set(); t.join(1)
        self.assertEqual(result,[None])

    def test_audio_only_if_enabled_stop_immediate(self):
        audio=mock.Mock()
        audio.proc=object()
        audio.tick.return_value=.5
        h=theme.HostTheme([],audio=audio)
        h.set_enabled(True,False,False,True)
        self.assertEqual(h.poll(0).brightness,.62)
        audio.start.assert_called_once()
        h.set_enabled(True,False,False,False)
        audio.stop.assert_called_once()
        self.assertIsNone(h.current)
        self.assertIsNone(h.poll(20))

    def test_audio_backoff_no_microphone(self):
        now=[10.]
        run=mock.Mock(side_effect=lambda a: "desk-out" if a==["pactl","get-default-sink"] else "1\tdefault-mic\tmodule")
        spawn=mock.Mock()
        a=theme.AudioMonitor(run=run,spawn=spawn,clock=lambda: now[0])
        for i in range(60): a.start()
        t=time.monotonic()+1
        while a._pending and time.monotonic()<t: time.sleep(.002)
        self.assertEqual(run.call_count,2)
        spawn.assert_not_called()
        next_time=a._retry
        self.assertGreater(next_time,10)
        now[0]=next_time+.001; a.start()
        t=time.monotonic()+1
        while a._pending and time.monotonic()<t: time.sleep(.002)
        self.assertAlmostEqual(a._retry-now[0],4)
        self.assertEqual(run.call_count,4)
        self.assertEqual(a.tick(),0.)

    def test_stale_probe_cannot_reopen_capture(self):
        entered, proceed=threading.Event(),threading.Event()
        def run(args):
            if args[1]=="get-default-sink":
                entered.set(); proceed.wait(1); return "desk"
            return "0\tdesk.monitor\tmodule"
        spawn=mock.Mock()
        a=theme.AudioMonitor(run=run,spawn=spawn)
        a.start(); self.assertTrue(entered.wait(1))
        a.stop(); proceed.set()
        time.sleep(.025)
        spawn.assert_not_called(); self.assertIsNone(a.proc)

    def test_service_config_fails_closed(self):
        self.put({"master":"false"})
        with self.assertRaises(ValueError): settings(self.p)
        self.put({})
        self.assertEqual(settings(self.p),((False,False,False,False), None, []))
        self.put({"palette_paths":"all"})
        with self.assertRaises(ValueError): settings(self.p)


if __name__ == "__main__":
    unittest.main()
