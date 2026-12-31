"""Small original vector glyphs rendered to raw RGBA; no theme image loader needed."""
from functools import lru_cache
from PIL import Image, ImageDraw
from gi.repository import GdkPixbuf,GLib,Gtk

@lru_cache(maxsize=20)
def _pix(which,size):
    scale=4
    im=Image.new('RGBA',(24*scale,24*scale))
    p=ImageDraw.Draw(im); color=(186,194,205,255)
    def cv(points):return tuple(round(q*scale) for q in points)
    def line(*xy,w=1.7):p.line(cv(xy),fill=color,width=max(2,round(w*scale)),joint='curve')
    def rect(x,y,x2,y2,r=2):p.rounded_rectangle(cv((x,y,x2,y2)),radius=round(r*scale),outline=color,width=round(1.7*scale))
    def circ(x,y,r):p.ellipse(cv((x-r,y-r,x+r,y+r)),outline=color,width=round(1.6*scale))
    if which==0:    # monitor
        rect(2.6,3.5,21.4,16.8);line(12,16.8,12,20);line(7.6,20,16.4,20)
    elif which==1: # key lights/linked colour circles
        for x,y in ((12,6),(6.5,15.3),(17.5,15.3)):circ(x,y,3.8)
        line(9.7,9.4,8.2,12.2);line(14.3,9.4,15.7,12.2)
    elif which==2: # keyboard
        rect(1.8,5,22.2,18.8)
        for y in (9,12.2):
            for x in (5.2,9.3,13.5,17.6):line(x,y,x+1.5,y,w=1.2)
        line(8.5,15.6,15.5,15.6,w=1.3)
    elif which==3: # folder
        line(2.5,17.8,2.5,5.5,9.2,5.5,11.4,8,20.8,8,20.8,18.4,3.2,18.4,w=1.8)
    elif which==4: # two adjustment sliders
        line(3,7.3,8.5,7.3);line(13.7,7.3,21,7.3);circ(11.1,7.3,2.6)
        line(3,16.5,13,16.5);line(18.3,16.5,21,16.5);circ(15.6,16.5,2.6)
    elif which==6: # refresh / update
        p.arc(cv((3.2,3.2,20.8,20.8)),start=25,end=185,fill=color,width=round(1.7*scale))
        p.arc(cv((3.2,3.2,20.8,20.8)),start=205,end=365,fill=color,width=round(1.7*scale))
        line(3.4,7.3,3.4,13.3,9.1,13.3,w=1.6);line(20.6,16.7,20.6,10.7,14.9,10.7,w=1.6)
    else: # diagnostic signal trace
        circ(12,12,9);line(4,12,8,12,10,8,12.6,16,15.2,10,17.1,12,20,12,w=1.5)
    im=im.resize((size,size),Image.Resampling.LANCZOS)
    return GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(im.tobytes()),GdkPixbuf.Colorspace.RGB,True,8,size,size,size*4)
def icon(which,size):return Gtk.Image.new_from_pixbuf(_pix(which,size))

@lru_cache(maxsize=2)
def switch_pixbuf(on):
    s=4
    im=Image.new('RGBA',(40*s,20*s))
    d=ImageDraw.Draw(im)
    d.rounded_rectangle((0,0,40*s-1,20*s-1),radius=10*s,fill='#ae6648' if on else '#343943',outline='#cf8868' if on else '#59616e',width=s)
    left=21 if on else 2
    d.ellipse((left*s,2*s,(left+16)*s,(2+16)*s), fill='#f0ece9')
    im=im.resize((40,20),Image.Resampling.LANCZOS)
    return GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(im.tobytes()),GdkPixbuf.Colorspace.RGB,True,8,40,20,160)
