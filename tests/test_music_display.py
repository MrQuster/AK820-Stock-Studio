import math
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch,MagicMock
from PIL import Image,ImageChops
from ak820_stock import ak820_music as m
from ak820_stock import media

class TestCaptions(unittest.TestCase):
    def test_multistamp_fraction_and_order(self):
        s=m.parse_lrc("[00:10.50][00:03.001]First\n[01:03]Next\n[99:99]no")
        self.assertEqual(s,((3.001,"First"),(10.5,"First"),(63.,"Next")))
    def test_offset_ahead(self):
        s=m.parse_lrc("\ufeff[offset:+150]\n[00:01.20]Здравствуйте")
        self.assertEqual(m.current_line(s,1.1),"Здравствуйте")
        self.assertEqual(m.current_line(s,.01),"")
    def test_negative_offset(self):
        self.assertEqual(m.parse_lrc("[offset:-500]\n[00:01]x")[0][0],1.5)
    def test_clear_lines_and_repeated_time(self):
        s=m.parse_lrc("[00:01]alpha\n[00:01]beta\n[00:02]\n")
        self.assertEqual(m.current_line(s,1.5),"beta")
        self.assertEqual(m.current_line(s,2.5),"")
    def test_incomplete_input(self):
        self.assertEqual(m.parse_lrc("[ar:Studio]\nplain text"),())
        self.assertEqual(m.current_line((),1),"")
    def test_bounded_input(self):
        for data in ("x"*(m.MAX_LRC+1),None):
            with self.assertRaises(ValueError): m.parse_lrc(data)
    def test_local_input(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"local.lrc"; p.write_text("[00:00]Кадр",encoding="utf-8-sig")
            self.assertEqual(media.LRC(p).line(0),"Кадр")
            with self.assertRaises(ValueError): m.load_lrc(p.with_suffix(".log"))

class TestArt(unittest.TestCase):
    def test_remote_rejected(self):
        with patch.object(m,'read_regular',side_effect=AssertionError) as r:
            for uri in ('http://host/a','https://host/a','data:image/png,abc','file://untrusted/a','../file.png','/proc/self/exe'):
                self.assertIsNone(m.read_cover(uri))
            self.assertFalse(r.called)
    def test_local_encoded_art(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'ночной кадр.png'; Image.new('RGB',(14,21),'red').save(p)
            a=m.read_cover(p.as_uri()); b=m.read_cover(str(p))
            self.assertIs(a,b); self.assertEqual(a.size,(14,21))
    def test_bad_file_falls_back(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'fake.png'; p.write_bytes(b'not image')
            self.assertIsNone(m.read_cover(str(p)))
    def test_device_fallback(self):
        self.assertIsNone(m.read_cover('/dev/zero'))
    def test_art_switch_skips_reads(self):
        with patch.object(m,'read_cover',side_effect=AssertionError):
            m.render_frame({**m.DEMO,'art_url':'/unknown.png'},{'art':False})
    def test_oversize_nonregular(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'stream.lrc'; os.mkfifo(p)
            with self.assertRaises(ValueError): m.load_lrc(p)
            p.unlink(); p.write_bytes(b'x'*(m.MAX_LRC+3))
            with self.assertRaises(ValueError): m.load_lrc(p)
    def test_cache_new_file(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'art.png'; Image.new('RGB',(4,5),'#abcdef').save(p)
            a=m.read_cover(str(p)); Image.new('RGB',(20,21),'pink').save(p)
            self.assertNotEqual(a.size,m.read_cover(str(p)).size)

class TestRenderer(unittest.TestCase):
    def test_dim_and_default(self):
        for state in (None,{},m.DEMO,{'status':'Paused'},{'status':'media.invalid'}):
            frame=m.render_frame(state); self.assertEqual((frame.size,frame.mode),((128,128),'RGB'))
    def test_master_hard_stop(self):
        with patch.object(m,'read_cover',side_effect=AssertionError):
            for s in (m.DEMO,{'status':'Paused'},{'status':'Playing','art_url':'/unknown.png'}):
                self.assertEqual(set(m.render_frame(s,{'master':False}).getdata()),{m.BG})
    def test_feature_stops(self):
        self.assertEqual(m.render_frame(m.DEMO,{'master':False}).tobytes(),m.render_frame(m.DEMO,{'music':False}).tobytes())
        self.assertEqual(m.render_frame({}, {'mode':'stats','stats':False}).tobytes(),m.render_frame({}, {'master':False}).tobytes())
    def test_static_pause_and_motion(self):
        for s,o in (({**m.DEMO,'status':'Paused'},{}),(m.DEMO,{'animation':False})):
            self.assertEqual(m.render_frame(s,o,seconds=1).tobytes(),m.render_frame(s,o,seconds=23).tobytes())
        self.assertNotEqual(m.render_frame(m.DEMO,{},seconds=1).tobytes(),m.render_frame(m.DEMO,{},seconds=2).tobytes())
    def test_optional_levels(self):
        self.assertNotEqual(m.render_frame({**m.DEMO,'bins':[0]}).tobytes(),m.render_frame({**m.DEMO,'bins':[1]}).tobytes())
        # Motion off also suppresses measured changes.
        self.assertEqual(m.render_frame({**m.DEMO,'bins':[0]},{'animation':False}).tobytes(),m.render_frame({**m.DEMO,'bins':[1]},{'animation':False}).tobytes())
    def test_lyrics_feature(self):
        no=m.render_frame(m.DEMO,{},lrc=()).tobytes()
        self.assertEqual(no,m.render_frame(m.DEMO,{'lyrics':False},lrc=m.DEMO_LRC).tobytes())
        self.assertNotEqual(no,m.render_frame(m.DEMO,lrc=m.DEMO_LRC).tobytes())
    def test_stats(self):
        a=m.render_frame({}, {'mode':'stats'}); b=m.render_frame({'stats':{'cpu':55,'memory':25,'gpu':'bad'}},{'mode':'stats'})
        self.assertNotEqual(a.tobytes(),b.tobytes())
    def test_broken_metadata(self):
        f=m.render_frame({'status':'Playing','position':float('nan'),'title':'\x00'*100,'artist':'Ж'*1000,'duration':float('inf')},{'accent':['#123']})
        self.assertEqual(f.size,(128,128))
    def test_transition_and_immediate_stop(self):
        v=m.PreviewSession(); a=v.draw({**m.DEMO,'status':'Paused'},seconds=0)
        b=v.draw({**m.DEMO,'title':'New','status':'Paused'},seconds=1)
        self.assertEqual(b.tobytes(),a.tobytes())
        c=v.draw({**m.DEMO,'title':'New','status':'Paused'},seconds=1.15)
        self.assertNotEqual(c.tobytes(),b.tobytes())
        e=v.draw(m.DEMO,{'master':False},seconds=1.16)
        self.assertEqual(e.tobytes(),m.render_frame(m.DEMO,{'master':False}).tobytes()); self.assertIsNone(v.previous)
    def test_transition_lyrics_off_no_old_line(self):
        v=m.PreviewSession(); v.draw(m.DEMO,seconds=0,lrc=m.DEMO_LRC)
        v.draw({**m.DEMO,'title':'Next'},seconds=.2,lrc=m.DEMO_LRC)
        x=v.draw(m.DEMO,{'lyrics':False},seconds=.22,lrc=m.DEMO_LRC)
        self.assertEqual(x.tobytes(),m.render_frame(m.DEMO,{'lyrics':False},seconds=.22).tobytes())
    def test_legacy_wrappers(self):
        t=media.Track(title='Локальный кадр',artist='Студия',status='Playing',position=32,length=100)
        self.assertEqual(media.render_music(t).size,(128,128)); self.assertEqual(media.render_stats((10,28,40)).size,(128,128))
    def test_cropping(self):
        for text in ('a'*200,'very long title ' * 14,'музыкальный режим '*20):
            f=m.render_frame({**m.DEMO,'title':text,'lyric':text},seconds=43)
            self.assertEqual(f.size,(128,128))
    def test_idle_static(self):
        self.assertEqual(m.render_frame({},seconds=1).tobytes(),m.render_frame({},seconds=123).tobytes())

class TestExport(unittest.TestCase):
    def test_gif_dimensions_duration_timing(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'music.gif'; m.export_gif(p,m.DEMO,fps=24,seconds=1)
            with Image.open(p) as im:
                self.assertEqual(im.size,(128,128)); self.assertEqual(im.n_frames,24)
                delays=[]
                for i in range(im.n_frames): im.seek(i); delays.append(im.info['duration'])
                self.assertEqual(sum(delays),1000); self.assertEqual({40,50},set(delays))
            decoded,delay=media.load_gif(p); self.assertEqual(len(decoded),len(delay))
    def test_export_errors(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'screen.gif'
            for secs,fps in [(float('nan'),20),(9,20),(8,30),(2,True),(3,31),(0,20)]:
                with self.assertRaises(ValueError): m.export_gif(p,m.DEMO,seconds=secs,fps=fps)
                self.assertFalse(p.exists())
            with self.assertRaises(ValueError): m.export_gif(p.with_suffix('.txt'),m.DEMO)
    def test_preserve_previous_on_error(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'screen.gif'; p.write_bytes(b'original')
            with patch.object(m.Image.Image,'save',side_effect=OSError):
                with self.assertRaises(OSError): m.export_gif(p,m.DEMO,seconds=1,fps=2)
            self.assertEqual(p.read_bytes(),b'original'); self.assertEqual(list(Path(d).iterdir()),[p])
    def test_compat_paused(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'test.gif'; m.export_gif(p,{**m.DEMO,'status':'Paused'},seconds=1,fps=3)
            with Image.open(p) as im: self.assertEqual(im.size,(128,128)); self.assertEqual(im.n_frames,1); self.assertEqual(im.info['duration'],1000)

class TestEditorImport(unittest.TestCase):
    def test_user_image_as_single_frame(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'wide.png'; Image.new("RGBA",(32,8),"red").save(p)
            frames,dt=media.load_gif(p)
            self.assertEqual(len(frames),1); self.assertEqual(frames[0].size,(128,128)); self.assertEqual(dt,[100])
            self.assertEqual(frames[0].getpixel((1,1)),(0,0,0))
    def test_fifo_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'fifo.gif';os.mkfifo(p)
            with self.assertRaises(ValueError): media.load_gif(p)
    def test_export_rejects_wrong_dims(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'frame.gif'
            with self.assertRaises(ValueError): media.save_gif(p,[Image.new("RGB",(32,11))],[100])
            self.assertFalse(p.exists())
    def test_long_durations_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'frame.gif';media.save_gif(p,[Image.new("RGB",(128,128),"red"),Image.new("RGB",(128,128),"blue")],[5000,1200])
            _,dt=media.load_gif(p);self.assertEqual(dt,[5000,1200])

class TestMPRIS(unittest.TestCase):
    def setUp(self):
        try: from gi.repository import Gio,GLib
        except ImportError: self.skipTest("optional PyGObject not installed")
        self.gio,self.glib=Gio,GLib
    def test_snapshot_from_actual_variant_types(self):
        G=self.glib
        prefix="org.mpris.MediaPlayer2."
        def call(dest,path,interface,method,par,reply,flags,timeout,cancel):
            if method=="ListNames": return G.Variant("(as)",(["org.unrelated",prefix+"A",prefix+"B"],))
            self.assertIn(dest,(prefix+"A",prefix+"B"))
            self.assertEqual(par.unpack(),("org.mpris.MediaPlayer2.Player",))
            media={"PlaybackStatus":G.Variant("s","Paused" if dest.endswith(".A") else "Playing"),
                "Metadata":G.Variant("a{sv}",{"xesam:title":G.Variant("s","Тест"),"xesam:artist":G.Variant("as",["One","Two"]),
                "mpris:length":G.Variant("x",95_500_000),"mpris:trackid":G.Variant("o","/test/Track"),
                "mpris:artUrl":G.Variant("s","file:///tmp/cover.png")}),"Rate":G.Variant("d",1.25),"Position":G.Variant("x",3_253_000)}
            return G.Variant("(a{sv})",(media,))
        mock=MagicMock(); mock.call_sync.side_effect=call
        with patch.object(self.gio,"bus_get_sync",return_value=mock):
            result=m.read_player()
        self.assertEqual((result["status"],result["title"],result["artist"]),("Playing","Тест","One, Two"))
        self.assertEqual((result["position"],result["duration"],result["rate"]),(3.253,95.5,1.25))
        self.assertEqual(result["track_id"],"/test/Track")
    def test_no_players(self):
        mock=MagicMock(); mock.call_sync.return_value=self.glib.Variant("(as)",(["org.example.Unrelated"],))
        with patch.object(self.gio,"bus_get_sync",return_value=mock):
            self.assertEqual(m.read_player()["status"],"Stopped")
        self.assertEqual(mock.call_sync.call_count,1)
    def test_bus_down(self):
        with patch.object(self.gio,"bus_get_sync",side_effect=self.glib.Error("no bus")):
            self.assertEqual(m.read_player()["status"],"Stopped")

if __name__=='__main__': unittest.main()
