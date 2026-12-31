"""Native SNI + dbusmenu, only on the current session bus; no XEmbed or autostart."""
from functools import lru_cache
from gi.repository import Gio,GLib
from PIL import Image,ImageDraw
V=GLib.Variant
WATCH='org.kde.StatusNotifierWatcher'; WATCH_PATH='/StatusNotifierWatcher'
ITEM='org.kde.StatusNotifierItem'; ITEM_PATH='/StatusNotifierItem'
MENU='com.canonical.dbusmenu'; MENU_PATH='/MenuBar'; PROPS='org.freedesktop.DBus.Properties'

def xml(iface,props,methods):
    return '<node><interface name="'+iface+'">'+''.join('<property name="'+k+'" type="'+v+'" access="read"/>' for k,v in props.items())+''.join('<method name="'+name+'">'+''.join('<arg type="'+typ+'" direction="'+direction+'"/>' for direction,types in (('in',inputs),('out',outputs)) for typ in types)+'</method>' for name,(inputs,outputs) in methods.items())+'</interface></node>'
STRINGS=dict(Category='Hardware',Id='ak820-stock-studio',Title='AK820 Studio',Status='Active',IconName='',IconThemePath='',OverlayIconName='',AttentionIconName='',AttentionMovieName='')
ITEM_XML=xml(ITEM,{**dict.fromkeys(STRINGS,'s'),'WindowId':'u','ItemIsMenu':'b','Menu':'o','IconPixmap':'a(iiay)','AttentionIconPixmap':'a(iiay)','OverlayIconPixmap':'a(iiay)','ToolTip':'(sa(iiay)ss)'},{'Activate':(['i','i'],[]),'SecondaryActivate':(['i','i'],[]),'ContextMenu':(['i','i'],[]),'Scroll':(['i','s'],[])})
MENU_XML=xml(MENU,{'Version':'u','TextDirection':'s','Status':'s','IconThemePath':'as'},{'GetLayout':(['i','i','as'],['u','(ia{sv}av)']),'GetGroupProperties':(['ai','as'],['a(ia{sv})']),'GetProperty':(['i','s'],['v']),'Event':(['i','s','v','u'],[]),'EventGroup':(['a(isvu)'],['ai']),'AboutToShow':(['i'],['b']),'AboutToShowGroup':(['ai'],['ai','ai'])})
@lru_cache(maxsize=1)
def pixmaps():
    base=Image.new('RGBA',(128,128));d=ImageDraw.Draw(base)
    d.rounded_rectangle((4,4,123,123),radius=25,fill='#ff9d79')
    d.rounded_rectangle((23,35,105,88),radius=10,outline='#2a1d18',width=6)
    for y in (49,63):
        for x in (35,51,67,83,95):d.rounded_rectangle((x,y,x+6,y+5),radius=2,fill='#2a1d18')
    d.rounded_rectangle((44,76,86,80),radius=2,fill='#2a1d18')
    out=[]
    for n in (16,22,32,48):
        r,g,b,a=base.resize((n,n),Image.Resampling.LANCZOS).split()
        out.append((n,n,Image.merge('RGBA',(a,r,g,b)).tobytes()))
    return out

def menu_properties(item):
    if item==0:return {'children-display':V('s','submenu')}
    labels={1:'Показать AK820 Studio',2:'Полностью выйти'}
    return {'label':V('s',labels[item]),'enabled':V('b',True),'visible':V('b',True)} if item in labels else {}
def select(props,names):return {k:v for k,v in props.items() if not names or k in names}
def layout(item,depth,names):
    return item,select(menu_properties(item),names),[V('(ia{sv}av)',layout(i,0,names)) for i in (1,2)] if item==0 and depth!=0 else []

class Tray:
    def __init__(self,connection,on_show,on_exit,on_ready):
        self.conn=connection;self.on_show=on_show;self.on_exit=on_exit;self.on_ready=on_ready
        self.ready=False;self.closed=False;self.owner=None;self.registered=False;self.serial=0;self.watch=0;self.subs=[];self.ids=[]
        if connection is None:return
        try:
            for path,xml,method,prop in ((ITEM_PATH,ITEM_XML,self.item_call,self.item_prop),(MENU_PATH,MENU_XML,self.menu_call,self.menu_prop)):
                node=Gio.DBusNodeInfo.new_for_xml(xml)
                self.ids.append(connection.register_object(path,node.interfaces[0],method,prop,None))
            self.watch=Gio.bus_watch_name_on_connection(connection,WATCH,Gio.BusNameWatcherFlags.NONE,self.appeared,self.vanished)
            self.subs.append(connection.signal_subscribe(WATCH,WATCH,None,WATCH_PATH,None,Gio.DBusSignalFlags.NONE,self.signal))
            self.subs.append(connection.signal_subscribe(WATCH,PROPS,'PropertiesChanged',WATCH_PATH,WATCH,Gio.DBusSignalFlags.NONE,self.signal))
            self.conn_closed=connection.connect('closed',lambda *_:self.lose())
        except (GLib.Error,RuntimeError,TypeError):self.close()
    def set_ready(self,value):
        value=bool(value and not self.closed and self.registered)
        if self.ready!=value:self.ready=value;self.on_ready(value)
    def lose(self):
        self.serial+=1;self.owner=None;self.registered=False;self.set_ready(False)
    def appeared(self,conn,name,owner):
        if self.closed:return
        self.lose();self.owner=owner
        def registered(conn,result,*_):
            if self.closed or self.owner!=owner:return
            try:conn.call_finish(result)
            except GLib.Error:self.set_ready(False);return
            self.registered=True;self.check_host()
        conn.call(owner,WATCH_PATH,WATCH,'RegisterStatusNotifierItem',V('(s)',(ITEM_PATH,)),None,Gio.DBusCallFlags.NO_AUTO_START,1000,None,registered)
    def vanished(self,*_):self.lose()
    def signal(self,conn,sender,path,interface,member,args):
        if self.closed or sender!=self.owner:return
        if member=='StatusNotifierHostUnregistered':self.set_ready(False)
        if member=='PropertiesChanged':
            iface,changed,invalidated=args.unpack()
            if 'IsStatusNotifierHostRegistered' not in changed and 'IsStatusNotifierHostRegistered' not in invalidated:return
            if changed.get('IsStatusNotifierHostRegistered') is False:self.set_ready(False)
        if member in ('StatusNotifierHostRegistered','StatusNotifierHostUnregistered','PropertiesChanged'):self.check_host()
    def check_host(self):
        if self.closed or not self.owner or not self.registered:return
        self.serial+=1;serial=self.serial;owner=self.owner
        def checked(conn,result,*_):
            if self.closed or self.owner!=owner or self.serial!=serial:return
            try:self.set_ready(conn.call_finish(result).get_child_value(0).get_variant().get_boolean())
            except GLib.Error:self.set_ready(False)
        self.conn.call(owner,WATCH_PATH,PROPS,'Get',V('(ss)',(WATCH,'IsStatusNotifierHostRegistered')),GLib.VariantType.new('(v)'),Gio.DBusCallFlags.NO_AUTO_START,1000,None,checked)
    def item_prop(self,conn,sender,path,interface,prop):
        if prop in STRINGS:return V('s',STRINGS[prop])
        if prop=='WindowId':return V('u',0)
        if prop=='ItemIsMenu':return V('b',False)
        if prop=='Menu':return V('o',MENU_PATH)
        if prop=='IconPixmap':return V('a(iiay)',pixmaps())
        if prop in ('AttentionIconPixmap','OverlayIconPixmap'):return V('a(iiay)',[])
        if prop=='ToolTip':return V('(sa(iiay)ss)',('',pixmaps(),'AK820 Studio','Открыть студию или полностью выйти'))
        return None
    def item_call(self,conn,sender,path,interface,method,args,inv):
        inv.return_value(V('()',()))
        if method in ('Activate','SecondaryActivate','ContextMenu'):GLib.idle_add(self.on_show)
    def menu_prop(self,conn,sender,path,interface,prop):
        return {'Version':V('u',3),'TextDirection':V('s','ltr'),'Status':V('s','normal'),'IconThemePath':V('as',[])}.get(prop)
    def event(self,item,name):
        if name=='clicked':
            if item==1:GLib.idle_add(self.on_show)
            elif item==2:GLib.idle_add(self.on_exit)
    def menu_call(self,conn,sender,path,interface,method,args,inv):
        values=args.unpack()
        if method=='GetLayout':
            item,depth,names=values
            if item not in (0,1,2):return inv.return_dbus_error('com.canonical.dbusmenu.InvalidMenuItem','Unknown item')
            v=V('(u(ia{sv}av))',(1,layout(item,depth,names)))
        elif method=='GetGroupProperties':
            ids,names=values;v=V('(a(ia{sv}))',([(item,select(menu_properties(item),names)) for item in (ids or [0,1,2]) if item in (0,1,2)],))
        elif method=='GetProperty':
            item,key=values;value=menu_properties(item).get(key)
            if value is None:return inv.return_dbus_error('com.canonical.dbusmenu.InvalidMenuItem','Unknown property')
            v=V('(v)',(value,))
        elif method=='Event':self.event(*values[:2]);v=V('()',())
        elif method=='EventGroup':
            errors=[]
            for item,name,*_ in values[0]:
                if item in (1,2):self.event(item,name)
                elif item!=0:errors.append(item)
            v=V('(ai)',(errors,))
        elif method=='AboutToShow':v=V('(b)',(False,))
        elif method=='AboutToShowGroup':v=V('(aiai)',([],[]))
        else:return inv.return_dbus_error('org.freedesktop.DBus.Error.UnknownMethod','Unsupported menu method')
        inv.return_value(v)
    def close(self):
        if self.closed:return
        self.closed=True;self.ready=False;self.serial+=1
        if self.watch:Gio.bus_unwatch_name(self.watch)
        if self.conn is not None:
            for n in self.subs:self.conn.signal_unsubscribe(n)
            if hasattr(self,'conn_closed'):self.conn.disconnect(self.conn_closed)
            for n in self.ids:
                if n:self.conn.unregister_object(n)
        self.ids.clear();self.subs.clear();self.watch=0
