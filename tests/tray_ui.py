"""Actual GTK and D-Bus protocol test; must be run on a private bus."""
from pathlib import Path
from types import SimpleNamespace
import os,sys,tempfile,threading,time
assert os.environ.get('AK820_TRAY_TEST_BUS')=='private'
os.environ['XDG_CONFIG_HOME']=tempfile.mkdtemp(prefix='ak820-tray-config-')
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ak820_stock import app,editor,tray
from gi.repository import Gio,GLib,Gtk
V=GLib.Variant
def pump():
    ctx=GLib.MainContext.default()
    while ctx.pending():ctx.iteration(False)
def until(pred,timeout=4):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        pump()
        if pred():return
        time.sleep(.01)
    raise AssertionError('Timed out: '+str(pred))
def connect():
    return Gio.DBusConnection.new_for_address_sync(os.environ['DBUS_SESSION_BUS_ADDRESS'],Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT|Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,None,None)
def name_op(c,m):
    payload=(tray.WATCH,0) if m=='RequestName' else (tray.WATCH,)
    return c.call_sync('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus',m,V('(su)' if m=='RequestName' else '(s)',payload),None,Gio.DBusCallFlags.NONE,1000,None).unpack()[0]
def call(c,name,path,iface,method,args=None):
    answer=[]
    def complete(con,res,*_):
        try:answer.append(con.call_finish(res))
        except GLib.Error as e:answer.append(e)
    c.call(name,path,iface,method,args,None,Gio.DBusCallFlags.NONE,1000,None,complete)
    until(lambda:bool(answer))
    if isinstance(answer[0],Exception):raise answer[0]
    return answer[0]
class Watcher:
    def __init__(self,c):
        self.c=c;self.host=True;self.items=[]
        xml='<node><interface name="org.kde.StatusNotifierWatcher"><property name="IsStatusNotifierHostRegistered" type="b" access="read"/><method name="RegisterStatusNotifierItem"><arg type="s" direction="in"/></method><signal name="StatusNotifierHostRegistered"/><signal name="StatusNotifierHostUnregistered"/></interface></node>'
        info=Gio.DBusNodeInfo.new_for_xml(xml).interfaces[0]
        def method(conn,sender,path,iface,method,args,inv):
            self.items.append((sender,args.unpack()[0]));inv.return_value(V('()',()))
        self.id=c.register_object(tray.WATCH_PATH,info,method,lambda *_:V('b',self.host),None)
        assert name_op(c,'RequestName')==1
    def host_change(self,host):
        self.host=host
        self.c.emit_signal(None,tray.WATCH_PATH,tray.WATCH,'StatusNotifierHostRegistered' if host else 'StatusNotifierHostUnregistered',None)
    def drop(self):name_op(self.c,'ReleaseName');self.c.unregister_object(self.id)
def new(bus=None,enabled=True):
    editor.write_json(editor.config().with_name('window.json'),{'hide_on_close':enabled})
    return app.App(SimpleNamespace(demo=False,smoke=False),tray_connection=bus)
def click_menu(c,name,id):
    call(c,name,tray.MENU_PATH,tray.MENU,'Event',V('(isvu)',(id,'clicked',V('s',''),0)))
def test():
    wbus=connect(); studio_bus=connect(); w=Watcher(wbus)
    a=new(studio_bus);until(lambda:a.tray.ready)
    assert w.items[-1]==(studio_bus.get_unique_name(),tray.ITEM_PATH)
    name=studio_bus.get_unique_name()
    icon=call(wbus,name,tray.ITEM_PATH,tray.PROPS,'Get',V('(ss)',(tray.ITEM,'IconPixmap'))).get_child_value(0).get_variant().unpack()
    assert [(x,y,len(b)) for x,y,b in icon]==[(n,n,n*n*4) for n in (16,22,32,48)]
    menu=call(wbus,name,tray.MENU_PATH,tray.MENU,'GetLayout',V('(iias)',(0,-1,[]))).unpack()
    assert menu[1][2][1][1]['label']=='Полностью выйти'
    a.master_switch.set_active(True);a.win.close();until(lambda:not a.win.get_visible())
    assert a.master and not a.closed
    call(wbus,name,tray.ITEM_PATH,tray.ITEM,'Activate',V('(ii)',(0,0)));until(a.win.get_visible)
    a.win.close();until(lambda:not a.win.get_visible());click_menu(wbus,name,1);until(a.win.get_visible)
    a.win.close();until(lambda:not a.win.get_visible());w.host_change(False);until(lambda:a.win.get_visible() and not a.tray.ready)
    w.host_change(True);until(lambda:a.tray.ready)
    a.win.close();until(lambda:not a.win.get_visible());w.drop();until(lambda:a.win.get_visible() and not a.tray.ready)
    a.win.close();until(lambda:a.closed);assert not a.master
    studio_bus.close_sync(None)
    w=Watcher(wbus)
    bbus=connect();b=new(bbus,False);until(lambda:b.tray.ready)
    b.win.close();until(lambda:b.closed);assert not b.master
    bbus.close_sync(None)
    c=new(connect());until(lambda:c.tray.ready)
    c.set_window_pref(False);assert editor.read_json(c.pref_path())['hide_on_close'] is False
    c.set_window_pref(True);c.goto(4);c.master_switch.set_active(True)
    stop=c.rgb_stop=threading.Event();done=threading.Event()
    def stream():
        assert stop.wait(3)
        time.sleep(.10);done.set()
    c.rgb_thread=threading.Thread(target=stream,daemon=True);c.rgb_thread.start()
    c.win.close();until(lambda:not c.win.get_visible());click_menu(wbus,c.tray.conn.get_unique_name(),2)
    until(lambda:c.shutting_down)
    assert stop.is_set() and not c.master
    until(lambda:c.closed);assert done.is_set()
    w.drop()
    print('SNI registration+pixmaps, DBusMenu, actual GTK close/restore/re-hide, watcher/host loss, opt-out, tray Exit + worker cancellation/wait: PASS')
if __name__=='__main__':test()

