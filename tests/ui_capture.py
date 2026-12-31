"""Display-required GTK smoke. Set AK820_SHOTS to an empty output directory for screenshots."""
from pathlib import Path
from types import SimpleNamespace
import os, sys, tempfile, time
os.environ['XDG_CONFIG_HOME']=tempfile.mkdtemp(prefix='ak820-gtk-config-')
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ak820_stock import app,editor,stock
from gi.repository import Gtk,Gdk,GLib

def pump(seconds=.10):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        while Gtk.events_pending():Gtk.main_iteration_do(False)
        time.sleep(.006)
def capture(studio,filename):
    pump()
    if not os.environ.get('AK820_SHOTS'):return
    out=Path(os.environ['AK820_SHOTS']);out.mkdir(parents=True,exist_ok=True)
    w=studio.win.get_window(); pix=Gdk.pixbuf_get_from_window(w,0,0,w.get_width(),w.get_height());assert pix is not None
    from PIL import Image
    mode='RGBA' if pix.get_has_alpha() else 'RGB'
    Image.frombytes(mode,(pix.get_width(),pix.get_height()),pix.get_pixels(),'raw',mode,pix.get_rowstride(),1).save(out/filename)
def run():
    live=app.App(SimpleNamespace(demo=False,smoke=False));pump()
    assert not live.master and not any(live.flags.values())
    capture(live,'00-idle.png')
    # Exercise two distinct, in-memory consents. Never import a real USB device.
    from unittest.mock import patch
    from ak820_stock import volatile
    called=[];sent=[];answer=[False]
    class Grant:
        def send_frame(self,c):sent.append(dict(c))
        def close(self):pass
    def fake_test(fp,colors,*,stop,approved):
        assert approved and len(colors)==81 and all(v=='#48ccbc' for v in colors.values())
        called.append(fp);return Grant()
    live.pin='a'*64;live.confirm=lambda *a:answer[0]
    with patch.object(volatile,'test_frame',side_effect=fake_test):
        live.goto(1);live.hardware(False);pump();assert not called
        live.master_switch.set_active(True);live.set_flag('rgb_anim',True)
        live.hardware(True);live.hardware(False);pump(.15);assert not called
        answer[0]=True;live.hardware(False);pump(.25);assert len(called)==1 and not sent and live.rgb_ready
        answer[0]=False;live.hardware(True);pump(.22);assert not sent
        answer[0]=True;live.hardware(True);pump(.25);assert sent
        live.master_switch.set_active(False);count=len(sent);pump(.30);assert len(sent)==count and not live.rgb_busy()
        live.master_switch.set_active(True);pump(.2);assert len(sent)==count and len(called)==1
        live.hardware(False);pump(.22);assert live.rgb_ready
        live.set_flag('rgb_anim',False);pump(.15);assert not live.rgb_busy() and not live.rgb_ready
    live.win.destroy();pump()
    studio=app.App(SimpleNamespace(demo=True,smoke=False))
    pump();assert studio.master and studio.flags['lyrics'] and len(studio.lrc)==3
    for i,n in enumerate(('display','keyboard','actions','profiles','settings','diagnostics')):
        studio.goto(i);pump()
        if i==1:
            assert len(studio.keybuttons)==81 and 'dial' not in studio.keybuttons
            studio.pick('space');studio.color_set('#80d6bb');studio.pick('space')
        if i==2:
            studio.profile['macros'][0]=[editor.chord('A',['Ctrl'],100),editor.chord('C',['Ctrl'],80)];studio.goto(2)
        if i==5:studio.probe()
        capture(studio,f'{i+1:02d}-{n}.png')
        print(n,'window',studio.win.get_size(),'min',studio.win.get_preferred_width()[0],'scroll',studio.sc.get_vadjustment().get_upper(),flush=True)
    studio.goto(0);studio.set_mode('stats');capture(studio,'07-stats.png');studio.set_mode('gif');capture(studio,'08-import.png')
    studio.goto(1);studio.master_switch.set_active(False);studio.tick();assert not studio.master and not studio.hw_once.get_sensitive()
    studio.master_switch.set_active(True);assert not studio.hw_once.get_sensitive()
    studio.goto(3);studio.choose_slot(1);studio.save(); assert editor.load()[1]==1
    studio.goto(5);studio.probe();assert studio.pin is None
    studio.win.destroy();pump()
    print('All six pages, music, GIF view, 81 keys, local colors/macros/storage and off boundary: PASS')
if __name__=='__main__':run()
