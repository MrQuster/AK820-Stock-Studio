"""Real GTK manual GIF/RGB path, fake passive USB and fake transfers only."""
from pathlib import Path
from types import SimpleNamespace
import os,sys,tempfile,time,threading,hashlib
from unittest.mock import patch
from PIL import Image,ImageDraw
os.environ['XDG_CONFIG_HOME']=tempfile.mkdtemp(prefix='ak820-gif-ui-')
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ak820_stock import app,manual_media,stock,volatile
from gi.repository import Gtk,Gdk,GLib

def pump():
    ctx=GLib.MainContext.default()
    while ctx.pending():ctx.iteration(False)
def until(f,timeout=4):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        pump()
        if f():return
        time.sleep(.01)
    raise AssertionError('Timeout')
def capture(a,file):
    end=time.monotonic()+.15
    while time.monotonic()<end:pump();time.sleep(.008)
    if not os.environ.get('AK820_SHOTS'):return
    out=Path(os.environ['AK820_SHOTS']);out.mkdir(parents=True,exist_ok=True)
    w=a.win.get_window();pix=Gdk.pixbuf_get_from_window(w,0,0,w.get_width(),w.get_height())
    mode='RGBA' if pix.get_has_alpha() else 'RGB'
    Image.frombytes(mode,(pix.get_width(),pix.get_height()),pix.get_pixels(),'raw',mode,pix.get_rowstride(),1).save(out/file)

def test():
    sample=Image.new('RGB',(128,128),'#ffffff')
    blob=app.App.imported_payload([sample],[1021]);assert blob[0]==3 and len(blob)==(3*8+1)*4096
    try:app.App.imported_payload([sample],[60000*2]);raise AssertionError('Oversized frame dwell accepted')
    except ValueError:pass
    fp='a'*64;enumeration=['1-2/1:12'];writes=[];prepared=[];mode=['success']
    ready=threading.Event();finish=threading.Event()
    source=Path(os.environ['XDG_CONFIG_HOME'])/'example.gif'
    frames=[]
    for n in range(8):
        im=Image.new('RGB',(128,128),'#19222e');d=ImageDraw.Draw(im)
        d.rounded_rectangle((8,8,119,119),radius=15,outline='#517c87',width=3);d.ellipse((22+n*7,29,66+n*7,73),fill='#e9a27d');d.rectangle((10,100,118,118),fill='#2b3e4a');d.text((16,103),'AK820 Studio',fill='white');frames.append(im)
    frames[0].save(source,save_all=True,append_images=frames[1:],duration=[90]*8,loop=0)
    def permission(_):return {'config_rw':True,'data_rw':True,'instance':enumeration[0]}
    def prepare(fingerprint,payload):
        assert fingerprint==fp
        prepared.append(bytes(payload));return manual_media.Plan(fp,enumeration[0],payload[0],len(payload)//4096,hashlib.sha256(payload).hexdigest(),len(payload),20,time.monotonic()+180,bytes(payload),'mock')
    def upload(plan,*,stop,approved,progress):
        assert approved and plan.instance==enumeration[0]
        writes.append(plan);progress(1,plan.blocks);ready.set()
        if mode[0]=='cancel':
            assert stop.wait(4)
            raise stock.Stopped('Simulated interrupt')
        if mode[0]=='fail':raise stock.ProtocolError('Simulated disconnect')
        if mode[0]=='wait':
            assert finish.wait(4)
        progress(plan.blocks,plan.blocks)
    d={'status':'descriptor-candidate','ports':[{'port':'1-2','fingerprint':fp}]}
    with patch.object(stock,'diagnose',return_value=d),patch.object(manual_media,'permission_status',side_effect=permission),patch.object(manual_media,'prepare',side_effect=prepare),patch.object(manual_media,'upload',side_effect=upload):
        a=app.App(SimpleNamespace(demo=False,smoke=False));a.goto(0);a.set_mode('gif');a.choose=lambda *_:str(source);a.open_img()
        assert a.frames and not writes and not prepared
        original=a.confirm_media
        a.confirm_media=lambda _:False;a.gif_send.clicked();until(lambda:a.gif_state=='idle' and bool(prepared));assert not writes
        # Show real confirmation dialog, but auto-accept only its synthetic test.
        def confirm(plan):
            def accept():
                windows=[w for w in Gtk.Window.list_toplevels() if isinstance(w,Gtk.Dialog) and w.get_title()=='Записать GIF на AK820 Pro?']
                if not windows:return True
                if os.environ.get('AK820_SHOTS'):
                    w=windows[0].get_window()
                    if w is None:return True
                    out=Path(os.environ['AK820_SHOTS']);out.mkdir(parents=True,exist_ok=True)
                    pix=Gdk.pixbuf_get_from_window(w,0,0,w.get_width(),w.get_height())
                    if pix:
                        mode='RGBA' if pix.get_has_alpha() else 'RGB'
                        Image.frombytes(mode,(pix.get_width(),pix.get_height()),pix.get_pixels(),'raw',mode,pix.get_rowstride(),1).save(out/'12-gif-confirm-mock.png')
                windows[0].response(Gtk.ResponseType.OK);return False
            GLib.timeout_add(150,accept);return original(plan)
        a.confirm_media=confirm
        mode[0]='wait';ready.clear();finish.clear();a.master_switch.set_active(True)
        finished_rgb=threading.Event();a.rgb_stop=threading.Event()
        def rgb_worker():
            assert a.rgb_stop.wait(3);time.sleep(.12);finished_rgb.set()
        a.rgb_thread=threading.Thread(target=rgb_worker,daemon=True);a.rgb_thread.start()
        a.gif_send.clicked()
        try:until(ready.is_set)
        except AssertionError:print('TRACE',a.gif_state,a.gif_message,a.pin,finished_rgb.is_set(),a.master,len(prepared),len(writes),flush=True);raise
        assert finished_rgb.is_set() and not a.master
        assert a.gif_state=='uploading' and a.read_recovery()==enumeration[0]
        capture(a,'13-gif-uploading.png')
        a.win.close();pump();assert not a.closed
        a.master_switch.set_active(True);assert not a.master
        a.goto(6);a.check_update();assert a.update_state=='idle'
        a.set_mode('gif');finish.set();until(lambda:a.gif_state=='success');assert len(writes)==1 and a.read_recovery() is None
        capture(a,'14-gif-success.png')
        a.confirm_media=lambda _:True;mode[0]='fail';a.gif_send.clicked();until(lambda:a.gif_state=='error')
        assert a.reconnect_instance==enumeration[0] and a.pin is None and not a.gif_send.get_sensitive()
        assert not a.connect_device();assert len(writes)==2
        a.win.destroy();pump()
        b=app.App(SimpleNamespace(demo=False,smoke=False));assert b.reconnect_instance==enumeration[0];assert not b.connect_device()
        enumeration[0]='1-2/1:13';assert b.connect_device() and not b.reconnect_instance
        b.set_mode('gif');b.choose=lambda *_:str(source);b.open_img();b.confirm_media=lambda _:True;b.confirm=lambda *_:True
        mode[0]='cancel';ready.clear();b.gif_send.clicked();until(ready.is_set)
        b.gif_cancel.clicked();until(lambda:b.gif_state=='error');assert b.reconnect_instance==enumeration[0]
        assert not b.master and not b.gif_send.get_sensitive() and len(writes)==3
        capture(b,'15-gif-reconnect.png')
        enumeration[0]='1-2/1:14';assert b.connect_device();b.goto(1);b.master_switch.set_active(True)
        sent=[];tested=[]
        class Grant:
            def send_frame(self,col):sent.append(col)
            def close(self):pass
        def fake_rgb(fp,col,*,stop,approved):
            assert approved;tested.append(col);return Grant()
        with patch.object(volatile,'test_frame',side_effect=fake_rgb):
            assert not any(b.flags[x] for x in ('theme','rgb_anim','audio'))
            b.hw_once.clicked();until(lambda:b.rgb_ready);assert len(tested)==1 and not sent
            assert b.hw_run.get_sensitive();capture(b,'16-rgb-confirmation.png')
            b.hw_run.clicked();until(lambda:bool(sent))
            b.master_switch.set_active(False);until(lambda:not b.rgb_busy());count=len(sent)
            b.master_switch.set_active(True);time.sleep(.23);pump();assert count==len(sent)
        b.win.destroy();pump()
    print('Real GTK mocked device: import no sends, exact confirmation dialog, stop/wait RGB, transfer progress, success, no close/updates while active, failure, persisted replug, cancel, static RGB two confirms/master stop: PASS')
if __name__=='__main__':test()

