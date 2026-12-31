"""Private MPRIS integration fixture. Run only inside a private dbus-run-session."""
import sys
import os
import subprocess
from gi.repository import Gio,GLib
from ak820_stock.ak820_music import read_player

NAME='org.mpris.MediaPlayer2.ak820_fixture'
XML="""<node><interface name="org.mpris.MediaPlayer2.Player">
<property name="PlaybackStatus" type="s" access="read"/>
<property name="Metadata" type="a{sv}" access="read"/>
<property name="Position" type="x" access="read"/>
<property name="Rate" type="d" access="read"/>
</interface></node>"""

def serve():
    bus=Gio.bus_get_sync(Gio.BusType.SESSION,None)
    node=Gio.DBusNodeInfo.new_for_xml(XML)
    meta={'xesam:title':GLib.Variant('s','Локальная проверка'),'xesam:artist':GLib.Variant('as',['Studio','Fixture']),
          'mpris:length':GLib.Variant('x',95_500_000),'mpris:artUrl':GLib.Variant('s','file:///not-supplied.png'),
          'mpris:trackid':GLib.Variant('o','/org/mpris/MediaPlayer2/Track1')}
    properties={'Metadata':GLib.Variant('a{sv}',meta),'PlaybackStatus':GLib.Variant('s','Playing'),'Position':GLib.Variant('x',3_253_000),'Rate':GLib.Variant('d',1.0)}
    bus.register_object('/org/mpris/MediaPlayer2',node.interfaces[0],None,lambda b,s,p,i,n:properties[n],None)
    bus.call_sync('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus','RequestName',GLib.Variant('(su)',(NAME,0)),None,Gio.DBusCallFlags.NONE,1000,None)
    print('ready',flush=True)
    GLib.MainLoop().run()

def check():
    assert read_player()['status']=='Stopped'
    proc=subprocess.Popen([sys.executable,__file__,'--serve'],stdout=subprocess.PIPE,text=True)
    try:
        assert proc.stdout.readline().strip()=='ready'
        value=read_player()
        assert value==dict(title='Локальная проверка',artist='Studio, Fixture',status='Playing',art_url='file:///not-supplied.png',position=3.253,duration=95.5,rate=1.,track_id='/org/mpris/MediaPlayer2/Track1'),value
    finally:
        proc.terminate(); proc.wait(timeout=1); proc.stdout.close()
    print('Private desktop-bus check: offline → playing, UTF-8, multi-artist, time, duration and file URI OK.')

if __name__=='__main__':
    if '--serve' in sys.argv: serve()
    else: check()
