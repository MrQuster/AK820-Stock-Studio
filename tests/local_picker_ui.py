"""Actual GTK local path/file selection, cancel, overwrite and hex color editing.

No mocked choose(), no USB, and no global decoder configuration changes. On
confined Arch run with AK820_TEST_EXPECT_SAFE_PICKER=1 and without forcing the
safe picker; other desktops can exercise this fallback explicitly.
"""
from pathlib import Path
from types import SimpleNamespace
import os,sys,tempfile,time
from PIL import Image
config=tempfile.mkdtemp(prefix='ak820-picker-config-')
os.environ['XDG_CONFIG_HOME']=config
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ak820_stock import app,local_picker
from gi.repository import Gtk,Gdk,GLib

def pump(seconds=.08):
    ctx=GLib.MainContext.default();end=time.monotonic()+seconds
    while time.monotonic()<end:
        while ctx.pending():ctx.iteration(False)
        time.sleep(.004)
def capture(win,filename):
    if not os.environ.get('AK820_SHOTS'):return
    w=win.get_window()
    if w is None:return
    pix=Gdk.pixbuf_get_from_window(w,0,0,w.get_width(),w.get_height())
    if not pix:return
    mode='RGBA' if pix.get_has_alpha() else 'RGB'
    out=Path(os.environ['AK820_SHOTS']);out.mkdir(parents=True,exist_ok=True)
    Image.frombytes(mode,(pix.get_width(),pix.get_height()),pix.get_pixels(),'raw',mode,pix.get_rowstride(),1).save(out/filename)

def drive(actions):
    """Operate actual modal dialog widgets using main-loop events."""
    work=list(actions);ticks=[0];errors=[]
    def tick():
        ticks[0]+=1
        try:
            wins=[w for w in Gtk.Window.list_toplevels() if w.get_name()=='ak820-local-picker' and w.get_visible()]
            if not wins:
                if ticks[0]>=100:raise AssertionError('Path dialog not visible')
                return True
            picker=wins[0]._ak820_picker
            if not work:return False
            action=work.pop(0);action(picker)
            return bool(work)
        except BaseException as e:
            errors.append(e)
            for w in Gtk.Window.list_toplevels():
                if isinstance(w,Gtk.Dialog):w.response(Gtk.ResponseType.CANCEL)
            return False
    source=GLib.timeout_add(45,tick)
    def checked():
        if GLib.MainContext.default().find_source_by_id(source):GLib.source_remove(source)
        if errors:raise errors[0]
        assert not work,'Not all picker actions ran'
    return checked

def type_path(path):
    return lambda picker:picker.entry.set_text(str(path))
def ok(picker):picker.ok.clicked()
def cancel(picker):picker.d.get_widget_for_response(Gtk.ResponseType.CANCEL).clicked()

def select_named(name):
    def action(picker):
        for row in picker.store:
            if row[0]==name:
                picker.tree.get_selection().select_path(row.path)
                return
        raise AssertionError('Missing file '+name)
    return action

def run():
    if os.environ.get('AK820_TEST_EXPECT_SAFE_PICKER')=='1':
        assert not local_picker.native_dialogs_available(),'Restricted backend should choose safe fallback automatically'
    else:os.environ['AK820_SAFE_PICKER']='1'
    base=Path(config)/'Материалы';base.mkdir();gif=base/'Пример.GIF';lrc=base/'Текст.lrc'
    frames=[Image.new('RGB',(32,32),c) for c in ('#ff9966','#44bbcc')]
    frames[0].save(gif,format='GIF',save_all=True,append_images=frames[1:],duration=100,loop=0)
    lrc.write_text('[00:00.00]Тестовая строка\n[00:02.00]Тест 2\n',encoding='utf-8')
    (base/'не-медиа.txt').write_text('not image')
    a=app.App(SimpleNamespace(demo=False,smoke=False));pump();a.set_mode('gif')
    checked=drive([type_path(base),ok,lambda p:capture(p.d,'17-safe-picker.png'),select_named(gif.name),ok]);a.open_img();checked()
    assert a.gifname==gif.name and len(a.frames)==2 and a.mode=='gif'
    checked=drive([cancel]);a.open_img();checked();assert a.gifname==gif.name and len(a.frames)==2
    a.set_mode('music');checked=drive([type_path(lrc),ok]);a.open_lrc();checked();assert a.lrcname==lrc.name and len(a.lrc)==2
    # Wrong extension stays in dialog and does not replace selected lyrics.
    def invalid(picker):
        assert 'формат' in picker.status.get_text().lower() or 'соответствует' in picker.status.get_text().lower()
    checked=drive([type_path(base/'не-медиа.txt'),ok,invalid,cancel]);a.open_lrc();checked();assert a.lrcname==lrc.name
    a.set_mode('gif');dest=base/'export.gif';dest.write_bytes(b'old')
    def armed(picker):
        assert picker.ok.get_label()=='Заменить' and dest.read_bytes()==b'old'
    checked=drive([type_path(dest),ok,armed,cancel]);a.export_gif();checked();assert dest.read_bytes()==b'old'
    checked=drive([type_path(dest),ok,armed,ok]);a.export_gif();checked()
    with Image.open(dest) as img:assert img.size==(128,128) and img.n_frames==2
    a.goto(1);pump();old=a.profile['colors']['esc'];assert isinstance(a.picker,local_picker.HexColor)
    a.picker.entry.set_text('invalid');a.picker.entry.emit('activate');assert a.profile['colors']['esc']==old and not a.picker.apply_btn.get_sensitive()
    a.picker.entry.set_text('#12ab9f');a.picker.apply_btn.clicked();assert a.profile['colors']['esc']=='#12ab9f'
    a.pick('space');assert a.picker.entry.get_text()==a.profile['colors']['space']
    capture(a.win,'18-safe-color.png');a.win.destroy();pump()
    print('Actual GTK dialogs: browse/select Unicode GIF, Cancel unchanged, typed LRC, invalid format, save cancel/overwrite, local RGB hex validation and swatch: PASS')
if __name__=='__main__':run()

