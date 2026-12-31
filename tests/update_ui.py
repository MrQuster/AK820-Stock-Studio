"""Update page interactive GTK test. All HTTP and privileged actions mocked."""
from pathlib import Path
from types import SimpleNamespace
import os,sys,tempfile,time,threading
from unittest.mock import patch
os.environ['XDG_CONFIG_HOME']=tempfile.mkdtemp(prefix='ak820-update-ui-')
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ak820_stock import app,update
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
    raise AssertionError('timeout')
def capture(a,filename):
    end=time.monotonic()+.15
    while time.monotonic()<end:pump();time.sleep(.008)
    if not os.environ.get('AK820_SHOTS'):return
    p=Path(os.environ['AK820_SHOTS']);p.mkdir(parents=True,exist_ok=True);w=a.win.get_window()
    from PIL import Image
    px=Gdk.pixbuf_get_from_window(w,0,0,w.get_width(),w.get_height());assert px is not None
    mode='RGBA' if px.get_has_alpha() else 'RGB'
    Image.frombytes(mode,(px.get_width(),px.get_height()),px.get_pixels(),'raw',mode,px.get_rowstride(),1).save(p/filename)
def test():
    a=app.App(SimpleNamespace(demo=False,smoke=False));pump();a.goto(6)
    candidate=update.Release('0.3.5','Проверка стабильного выпуска.\n• Обновлён интерфейс.\n• Исправлены ошибки.',1234567)
    begin=threading.Event();finish=threading.Event();stopped=threading.Event();releases=[]
    def install(v,cb):
        releases.append(v);assert stopped.is_set() and not a.master
        begin.set();cb('Проверяем пакет…');assert finish.wait(4)
    with patch.object(update,'request_metadata',return_value=candidate) as check,patch.object(update,'install_available',return_value=True),patch.object(update,'install',side_effect=install) as priv:
        a.goto(6);assert check.call_count==0 and priv.call_count==0
        a.check_btn.clicked();until(lambda:a.update_state=='available')
        assert '0.3.5' in a.install_btn.get_label();capture(a,'09-update-available.png')
        a.master_switch.set_active(True);stop=a.rgb_stop=threading.Event()
        def rgb():
            assert stop.wait(3);time.sleep(.15);stopped.set()
        a.rgb_thread=threading.Thread(target=rgb,daemon=True);a.rgb_thread.start()
        a.confirm=lambda *_:False;a.install_btn.clicked();pump();assert a.master and priv.call_count==0
        a.confirm=lambda *_:True;a.install_btn.clicked()
        assert a.update_state=='stopping' and not a.master
        until(begin.is_set);until(lambda:a.update_log=='Проверяем пакет…')
        a.master_switch.set_active(True);assert not a.master and not a.master_switch.get_active()
        a.win.close();pump();assert not a.closed
        a.request_exit();pump();assert not a.closed and a.win.get_visible()
        capture(a,'10-update-installing.png')
        finish.set();until(lambda:a.update_state=='installed')
        assert releases==['0.3.5'] and a.restart_btn.get_visible() and not a.install_btn.get_visible()
        capture(a,'11-update-installed.png')
        with patch.object(app.os,'access',return_value=True):a.restart_btn.clicked();until(lambda:a.closed)
        assert a.restart_requested
    b=app.App(SimpleNamespace(demo=False,smoke=False));b.goto(6)
    with patch.object(update,'request_metadata',return_value=candidate),patch.object(update,'install_available',return_value=True),patch.object(update,'install',side_effect=ValueError('Системная авторизация отменена')):
        b.check_btn.clicked();until(lambda:b.update_state=='available')
        b.install_btn.clicked();until(lambda:b.update_state=='error')
        assert not b.master and not b.restart_btn.get_visible() and b.check_btn.get_sensitive()
    b.request_exit();until(lambda:b.closed)
    print('Update GTK: explicit check, confirm active session, await RGB stop, no enable/exit during install, progress, success/restart, auth cancel/retry: PASS')
if __name__=='__main__':test()

