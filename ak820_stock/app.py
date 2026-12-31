"""AK820 Studio for stock firmware. Local authoring, passive diagnosis and preview only."""
import argparse, datetime, os, signal, threading, time
from pathlib import Path
import gi
gi.require_version("Gtk","3.0")
from gi.repository import Gtk, Gdk, GdkPixbuf, Gio, GLib, Pango
from PIL import Image
from . import stock, media, editor, update, __version__
from .layout import LAYOUT
from .style import CSS
from .glyphs import icon as studio_icon, switch_pixbuf
from .tray import Tray

PAGES=('Дисплей','Подсветка','Назначения','Профили','Настройки','Диагностика','Обновления')
ICONS=('video-display-symbolic','preferences-color-symbolic','input-keyboard-symbolic','folder-symbolic','preferences-system-symbolic','dialog-information-symbolic')
FEATURES={'music':('Медиаплеер','Название, исполнитель и позиция через MPRIS.'),
'art':('Обложка','Только локальное изображение от плеера.'),
'animation':('Анимация','Плавное движение в музыкальном кадре.'),
'visualizer':('Визуализация','Графический мотив во время воспроизведения.'),
'lyrics':('Текст песни','Текущая строка из выбранного файла .lrc.'),
'stats':('Системные датчики','CPU, память и доступный датчик GPU.'),
'theme':('Цвет рабочего стола','Акцент из локальной палитры Matugen или Pywal.'),
'autoprofile':('Профиль по окну','Выбор локального профиля по классу окна Hyprland.'),
'rgb_anim':('Цветовая волна','Движение цвета на макете клавиатуры.'),
'audio':('Пульс под музыку','Яркость от системного аудиовыхода. Микрофон не используется.')}
DEMO={'status':'Playing','title':'Тихая орбита','artist':'AK820 Studio · демо','position':14.,'duration':108.,'art_url':''}
DEMO_LRC='[00:00.00]В окне ещё светло\n[00:12.00]Огни вдоль улиц\n[00:26.00]Затихают к утру'
NAMES={k:label for k,label,*_ in LAYOUT}

def cls(widget,*names):
    for n in names:widget.get_style_context().add_class(n)
    return widget
def toggled(widget,active):
    (widget.get_style_context().add_class if active else widget.get_style_context().remove_class)('sel')
def label(text='',kind=None,wrap=False):
    w=Gtk.Label(label=text,xalign=0)
    if kind:cls(w,kind)
    if wrap:w.set_line_wrap(True);w.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR);w.set_max_width_chars(44)
    return w
def box(spacing=8,h=False):return Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL if h else Gtk.Orientation.VERTICAL,spacing=spacing)
def put(parent,w,expand=False):parent.pack_start(w,expand,expand,0);return w
def btn(text,callback,kind=None):
    w=Gtk.Button(label=text);w.connect('clicked',lambda _:callback())
    return cls(w,kind) if kind else w
def combo(seq,index=0):
    w=Gtk.ComboBoxText()
    for x in seq:w.append_text(str(x))
    w.set_active(index);return w
def rule(p):return put(p,cls(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL),'rule'))
def panel(p,title='',eyebrow=None,expand=False):
    w=put(p,cls(box(9),'panel'),expand)
    if eyebrow:put(w,label(eyebrow,'eyebrow-muted'))
    if title:put(w,label(title,'section'))
    return w
def field(p,title,control,detail=None):
    r=put(p,box(9,True)); r.set_valign(Gtk.Align.CENTER); info=put(r,box(2),True);put(info,label(title,None,True))
    if detail:put(info,label(detail,'micro',True))
    accessible=control.get_accessible()
    if accessible: accessible.set_name(title)
    control.set_valign(Gtk.Align.CENTER);put(r,control);return control
def sw(active,callback):
    s=cls(Gtk.ToggleButton(),'studio-toggle');s.set_active(active)
    image=Gtk.Image.new_from_pixbuf(switch_pixbuf(bool(active)));s.add(image)
    def flip(w):
        value=w.get_active();image.set_from_pixbuf(switch_pixbuf(value));callback(value)
    s.connect('toggled',flip);return s
def color_button(value,callback):
    col=Gtk.ColorButton();r=Gdk.RGBA();r.parse(value);col.set_rgba(r)
    def changed(w):
        c=w.get_rgba();callback('#%02x%02x%02x'%tuple(round(x*255) for x in (c.red,c.green,c.blue)))
    col.connect('color-set',changed);return col
def fmt(v):return f'{int(v)//60}:{int(v)%60:02d}'

class App:
    def __init__(self,args,application=None,tray_connection=None):
        from . import ak820_music as music,theme
        self.music=music;self.preview_session=music.PreviewSession();self.lrc_key=None;self.theme=theme;self.args=args;self.profiles,self.idx,notice=editor.load()
        self.master=False;self.flags=dict.fromkeys(FEATURES,False);self.page=0;self.mode='music';self.active_key='esc';self.macro_slot=0
        self.update_state='idle';self.update_release=None;self.update_detail='Проверка запускается только вручную.'
        self.update_log='';self.update_thread=None;self.update_view=None;self.restart_requested=False
        self.application=application;self.tray=None;self.tray_note=None;self.shutting_down=False;self.query_thread=None
        self.hide_on_close=self.load_window_pref()
        self.closed=False;self.generation=0;self.pending=False;self.last_query=0.;self.next_data=0.;self.last_frame=0.;self.last_palette=0.;self.last_stamp=None;self.dirty=False;self.rgb_ready=False;self.RGB_WAIT_SECONDS=60
        self.state={};self.updated=time.monotonic();self.origin=self.updated; self.demo=bool(args.demo)
        self.host_lock=threading.Lock();self.host=theme.HostTheme(profiles=self.profiles);self.accent=None;self.brightness=1.;self.stats=media.Stats();self.values=(None,None,None)
        self.frames=[];self.delays=[];self.gifname='';self.gif_start=0.;self.lrc=();self.lrcname='';self.profile_error=notice
        self.win=Gtk.Window(title='AK820 Studio');
        if application:application.add_window(self.win)
        self.win.set_default_size(1120,760);self.win.connect('destroy',self.close);self.win.connect('delete-event',self.before_close)
        provider=Gtk.CssProvider(); provider.load_from_data(CSS.encode());Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),provider,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        root=box(0,True);self.win.add(root);sidebar=put(root,cls(box(10),'sidebar'));sidebar.set_size_request(193,-1)
        brand=put(sidebar,box(9,True));put(brand,label('AK','logo'));names=put(brand,box(0));put(names,label('AK820 Studio','brand'));put(names,label('Pro  /  Stock 1.14','micro'))
        spacer=put(sidebar,box());spacer.set_size_request(-1,3);put(sidebar,label('РАБОЧЕЕ МЕСТО','eyebrow-muted'))
        self.nav=[]
        for i,n in enumerate(PAGES):
            b=Gtk.Button();cls(b,'nav');line=box(11,True);b.add(line);put(line,studio_icon(i,16));put(line,label(n));put(sidebar,b);b.connect('clicked',lambda _,i=i:self.goto(i));self.nav.append(b)
        put(sidebar,box(),True);rule(sidebar);self.master_switch=sw(False,self.set_master);field(sidebar,'Синхронизация',self.master_switch)
        self.master_note=put(sidebar,label('Выключена','micro')); self.scope=put(sidebar,label('Родная прошивка 1.14','safety'))
        put(sidebar,btn('Полностью выйти',self.request_exit,'chip'))
        content=put(root,cls(box(11),'body'),True); head=put(content,box(8,True));self.kicker=put(head,label('','eyebrow'),True);put(head,label('ЛОКАЛЬНАЯ СТУДИЯ','tag'))
        self.page_title=put(content,label('','title'));self.page_sub=put(content,label('','lead',True)); self.page_sub.set_max_width_chars(100)
        self.sc=put(content,Gtk.ScrolledWindow(),True);self.sc.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC);self.sc.set_propagate_natural_height(False)
        self.body=box(12); self.sc.add(self.body)
        footer=put(content,cls(box(8,True),'statusline')); self.status=put(footer,label(notice or 'Готово к работе','muted'),True);self.status.set_ellipsize(Pango.EllipsizeMode.END); self.profilenote=put(footer,label('','pill'))
        self.preview=None; self.keybuttons={}; self.pagecontrols={}; self.modebuttons={}
        self.goto(0);self.win.show_all()
        connection=tray_connection or (application.get_dbus_connection() if application and not self.demo and not args.smoke else None)
        self.tray=Tray(connection,self.restore,self.request_exit,self.tray_changed)
        if self.demo:
            for k in ('music','lyrics','art','animation','visualizer'):self.flags[k]=True
            self.state=dict(DEMO);self.lrc=music.parse_lrc(DEMO_LRC);self.lrcname='Строки демонстрации';self.lrc_key=self.track_key();self.master_switch.set_active(True);self.goto(0)
        self.timer=GLib.timeout_add(40,self.tick)
        if args.smoke:GLib.timeout_add(200,self.smoke)

    @property
    def profile(self):return self.profiles[self.idx]
    def notify(self,text):self.status.set_text(text);self.status.set_tooltip_text(text);return False
    def changed(self,feedback=None):self.dirty=True;self.update_profile_note();self.notify(feedback or 'Изменения в черновике. Сохраните их в «Профилях».')
    def update_profile_note(self):self.profilenote.set_text(('●  ' if self.dirty else '')+self.profile['name'])
    def toggle_host(self):
        self.generation+=1
        with self.host_lock:
            self.host.set_enabled(self.master,self.flags['theme'],self.flags['autoprofile'],self.flags['audio'])
        if not self.master or not self.flags['theme']:self.accent=None
        if not self.master or not self.flags['audio']:self.brightness=1.
    def set_master(self,value):
        if value and self.update_state in ('stopping','installing','installed'):
            self.master_switch.set_active(False);self.notify('Для продолжения синхронизации завершите обновление и перезапустите студию.');return
        self.master=value
        if not value:self.stop_rgb()
        self.toggle_host();self.last_query=0.;self.next_data=0.;self.last_stamp=None
        self.master_note.set_text(('Демо · без опроса устройств' if self.demo else 'По выбранным источникам') if value else 'Выключена')
        if not value:self.state={};self.values=(None,None,None)
        elif self.demo:self.state=dict(DEMO);self.updated=time.monotonic()
        self.notify('Синхронизация включена' if value else 'Синхронизация остановлена')
    def flag(self,p,k,detail=False):
        title,description=FEATURES[k]; w=field(p,title,sw(self.flags[k],lambda value:self.set_flag(k,value)),description if detail else None);self.pagecontrols[k]=w
    def set_flag(self,k,value):
        self.flags[k]=value
        if not value and k in ('theme','audio','rgb_anim'):self.stop_rgb()
        self.toggle_host();self.last_query=0.;self.next_data=0.;self.last_stamp=None
        if k=='music':
            self.state=dict(DEMO) if self.demo and self.master and value else {};self.updated=time.monotonic()
        if k=='stats' and not value:self.values=(None,None,None)
    def goto(self,i):
        self.page=i;self.preview=None;self.tray_note=None;self.update_view=None;self.keybuttons={};self.pagecontrols={};self.modebuttons={};self.last_stamp=None;self.last_palette=0.
        for c in self.body.get_children():c.destroy()
        for j,b in enumerate(self.nav):toggled(b,j==i)
        self.kicker.set_text(f'AK820 PRO    /    {i+1:02d}');self.update_profile_note();self.sc.get_vadjustment().set_value(0)
        (self.display,self.keyboard,self.actions,self.profiles_ui,self.settings,self.diag,self.updates)[i]();self.body.show_all()
    def heading(self,t,sub):self.page_title.set_text(t);self.page_sub.set_text(sub)
    def choose(self,title,pattern=None,save=False,name=''):
        d=Gtk.FileChooserDialog(title=title,transient_for=self.win,action=Gtk.FileChooserAction.SAVE if save else Gtk.FileChooserAction.OPEN)
        d.add_buttons('Отмена',Gtk.ResponseType.CANCEL,'Сохранить' if save else 'Открыть',Gtk.ResponseType.OK)
        if pattern:
            f=Gtk.FileFilter();f.set_name(pattern);f.add_pattern(pattern);d.add_filter(f)
        if save:d.set_do_overwrite_confirmation(True);d.set_current_name(name)
        result=d.get_filename() if d.run()==Gtk.ResponseType.OK else None;d.destroy();return result
    def confirm(self,t,sub):
        d=Gtk.MessageDialog(transient_for=self.win,modal=True,message_type=Gtk.MessageType.QUESTION,buttons=Gtk.ButtonsType.NONE,text=t);d.format_secondary_text(sub)
        d.add_buttons('Отмена',Gtk.ResponseType.CANCEL,'Продолжить',Gtk.ResponseType.OK);ok=d.run()==Gtk.ResponseType.OK;d.destroy();return ok
    def display(self):
        self.heading('Экран клавиатуры','Соберите музыкальный экран в его родном разрешении. Предпросмотр работает на компьютере.')
        bar=put(self.body,box(6,True))
        for m,n in (('music','Музыка'),('stats','Датчики'),('gif','GIF / фото')):
            self.modebuttons[m]=put(bar,btn(n,lambda m=m:self.set_mode(m),'chip'));toggled(self.modebuttons[m],m==self.mode)
        cols=put(self.body,box(12,True))
        left=panel(cols,'','ПРЕДПРОСМОТР',True); left.set_hexpand(True)
        well=put(left,cls(box(8),'well')); well.set_halign(Gtk.Align.FILL)
        self.viewer=put(well,Gtk.Overlay());self.viewer.set_halign(Gtk.Align.CENTER);self.preview=cls(Gtk.Image(),'lens');self.viewer.add(self.preview);self.emptyhero=box(6);self.emptyhero.set_halign(Gtk.Align.CENTER);self.emptyhero.set_valign(Gtk.Align.CENTER);self.emptyhero.add(studio_icon(0,38));self.emptytext=put(self.emptyhero,label('Монитор в ожидании','muted'));self.emptyhero.set_no_show_all(True);self.viewer.add_overlay(self.emptyhero)
        self.preview.set_size_request(256,256);self.preview.set_halign(Gtk.Align.CENTER);self.preview.set_valign(Gtk.Align.CENTER)
        ident=put(well,box(6,True)); put(ident,label('TFT  /  128 × 128','mono'),True);put(ident,label('2×','mono'))
        self.playtitle=put(left,label('','section'));self.playtitle.set_ellipsize(Pango.EllipsizeMode.END);self.playtitle.set_max_width_chars(31)
        self.playmeta=put(left,label('','muted')); self.playmeta.set_ellipsize(Pango.EllipsizeMode.END);self.playmeta.set_max_width_chars(37)
        controls=put(left,box(6,True));put(controls,btn('Экспорт GIF…',self.export_gif,'cta'));put(controls,btn('Проверить кадры',self.simulate))
        right=put(cols,box(9),True);right.set_hexpand(True)
        if self.mode=='music':
            p=panel(right,'Музыка','СОДЕРЖИМОЕ')
            for k in ('music','art','animation','visualizer','lyrics'):self.flag(p,k)
            rule(p);put(p,btn('Выбрать файл .lrc…',self.open_lrc));put(p,label(self.lrcname or 'Текст берётся из вашего файла с временными метками.','micro',True))
        elif self.mode=='stats':
            p=panel(right,'Телеметрия','СОДЕРЖИМОЕ');self.flag(p,'stats',True);put(p,label('Датчик без данных отображается прочерком.','micro',True))
        else:
            p=panel(right,'Локальный файл','СОДЕРЖИМОЕ');put(p,btn('Открыть GIF или фото…',self.open_img,'cta'));put(p,label(self.gifname or 'Файл не выбран. Кадр вписывается без растягивания.','micro',True))
        note=panel(right,'Вывод на клавиатуру');put(note,label('Потоковый режим дисплея на родной 1.14 не подтверждён. Кадры можно сохранить в GIF, но не отправить в память клавиатуры.','muted',True))
        self.update_preview(time.monotonic())
    def set_mode(self,m):
        self.mode=m;self.gif_start=time.monotonic();self.goto(0)
    def open_lrc(self):
        path=self.choose('Синхронный текст','*.lrc')
        if path:
            try:
                l=self.music.load_lrc(path)
                if not l:raise ValueError('В файле нет строк с метками времени')
                self.lrc=l;self.lrc_key=self.track_key();self.lrcname=Path(path).name;self.set_flag('lyrics',True);self.goto(0);self.notify(f'Текст загружен: {len(l)} строк')
            except Exception as e:self.notify(str(e))
    def open_img(self):
        path=self.choose('Открыть GIF или изображение')
        if path:
            try:self.frames,self.delays=media.load_gif(path);self.gifname=Path(path).name;self.set_mode('gif');self.notify(f'Загружено кадров: {len(self.frames)}')
            except Exception as e:self.notify(str(e))
    def track_key(self):
        if not self.state.get('title'):return None
        return (self.state.get('track_id') or '',self.state.get('title') or '',self.state.get('artist') or '')
    def snapshot(self,advance=0.):
        s=dict(self.state) if self.master and self.flags['music'] else {}
        if s.get('status')=='Playing':
            pos=float(s.get('position',0))+max(0.,time.monotonic()-self.updated)*float(s.get('rate',1.))+advance;dur=float(s.get('duration',0) or 0)
            s['position']=(pos%dur if self.demo and dur else min(pos,dur) if dur else pos)
        s['stats']=dict(zip(('cpu','gpu','memory'),self.values));return s
    def frame(self,now,advance=0.,live=False):
        if self.mode=='gif':
            if not self.frames:return Image.new('RGB',(128,128),'#15191e')
            t=int(((now-self.gif_start if self.master else 0)+advance)*1000)%sum(self.delays)
            for im,d in zip(self.frames,self.delays):
                if t<d:return im
                t-=d
            return self.frames[-1]
        opt=dict(self.flags,master=self.master,mode=self.mode,accent=self.accent or self.profile['accent'])
        render=self.preview_session.draw if live else self.music.render_frame
        key=self.track_key()
        if key and self.lrc and self.lrc_key is None:self.lrc_key=key
        return render(self.snapshot(advance),opt,seconds=(now-self.origin+advance if self.master and self.flags['animation'] else 0),lrc=self.lrc if key and key==self.lrc_key else ())
    def update_preview(self,now):
        if self.preview is None:return
        if self.mode=='gif':t=self.gifname or 'Откройте изображение';sub=f'{len(self.frames)} кадров' if self.frames else 'Локальная медиатека'
        elif self.mode=='stats':t='Датчики компьютера';sub='Обновление раз в секунду' if self.master and self.flags['stats'] else 'Источник отключён'
        elif not self.master:t='Синхронизация выключена';sub='Включите её внизу боковой панели'
        elif not self.flags['music']:t='Медиаплеер выключен';sub='Включите источник справа'
        else:t=self.state.get('title') or 'Ждём плеер';sub=self.state.get('artist') or 'Нет доступных данных MPRIS'
        self.playtitle.set_text(t);self.playmeta.set_text(sub)
        blank=(self.mode=='gif' and not self.frames) or (self.mode=='stats' and not (self.master and self.flags['stats'])) or (self.mode=='music' and not (self.master and self.flags['music']))
        if blank:
            self.emptytext.set_text('Нет изображения' if self.mode=='gif' else 'Источник выключен');self.emptyhero.show()
            for widget in self.emptyhero.get_children():widget.show()
        else:self.emptyhero.hide()
        animated=self.master and ((self.mode=='music' and self.flags['music'] and self.state.get('status')=='Playing' and self.flags['animation']) or (self.mode=='gif' and len(self.frames)>1))
        stamp=(self.mode,self.master,tuple(self.flags.values()),self.accent,self.profile['accent'],self.updated,self.values,int(now*20) if animated else int(now) if self.master and self.mode=='music' else 0)
        if stamp==self.last_stamp:return
        self.last_stamp=stamp; im=self.frame(now,live=True).convert('RGB').resize((256,256),Image.Resampling.NEAREST)
        pb=GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(im.tobytes()),GdkPixbuf.Colorspace.RGB,False,8,256,256,256*3);self.preview.set_from_pixbuf(pb)
    def export_frames(self):
        if self.mode=='gif':
            if not self.frames:raise ValueError('Сначала откройте GIF или фото')
            return self.frames,self.delays
        n=48 if self.mode=='music' and self.master and self.flags['animation'] and self.flags['music'] and self.state.get('status')=='Playing' else 1
        now=time.monotonic();return [self.frame(now,i*.08) for i in range(n)],[80]*n
    def export_gif(self):
        path=self.choose('Экспорт 128 × 128','*.gif',True,'ak820-display.gif')
        if path:
            try:frames,dt=self.export_frames();media.save_gif(path,frames,dt);self.notify(f'GIF сохранён: {Path(path).name}')
            except Exception as e:self.notify(str(e))
    def simulate(self):
        try:
            frames,dt=self.export_frames();payload=stock.encode_screen(frames,dt);stock.Engine(stock.Mock()).screen_simulate(payload);self.notify(f'Проверено кадров: {len(frames)}. Передача выполнена только в симуляторе.')
        except Exception as e:self.notify(str(e))

    def keyboard(self):
        self.heading('Подсветка','Выберите клавишу на схеме, чтобы изменить её цвет в локальном профиле.')
        p=panel(self.body,'','ANSI   /   81 КЛАВИША + ЭНКОДЕР')
        grid=put(p,Gtk.Grid());grid.set_column_homogeneous(True);grid.set_row_homogeneous(True);grid.set_size_request(-1,226)
        for k,caption,x,y,w in LAYOUT:
            b=btn(caption,(lambda:self.goto(2)) if k=='dial' else (lambda k=k:self.pick(k)), 'dial' if k=='dial' else 'key')
            b.set_margin_top(1);b.set_margin_bottom(2);b.set_margin_start(1);b.set_margin_end(2); b.set_tooltip_text('Крутилка: локальное назначение' if k=='dial' else k)
            b.get_accessible().set_name('Крутилка' if k=='dial' else 'Клавиша '+k)
            grid.attach(b,x,y,w,4)
            if k!='dial':
                b.set_name('cap'+str(stock.KEYS[k]));self.keybuttons[k]=b;toggled(b,k==self.active_key)
        self.keycss=Gtk.CssProvider()
        for b in self.keybuttons.values():b.get_style_context().add_provider(self.keycss,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION+1)
        self.rgb_cache=None;self.paint_view(time.monotonic())
        rule(p);r=put(p,box(9,True));put(r,label('Цвет','muted'));self.keylabel=put(r,label(NAMES[self.active_key],'section'));self.picker=put(r,color_button(self.profile['colors'][self.active_key],self.color_set));put(r,btn('Для всех клавиш',self.fill));put(r,box(),True);put(r,btn('Проверить кадр',self.check_rgb))
        c=put(self.body,box(12,True));left=panel(c,'Палитра',expand=True);right=panel(c,'Динамика',expand=True)
        self.flag(left,'theme',True);self.flag(right,'rgb_anim');self.flag(right,'audio')
        v=panel(self.body,'Вывод RGB');put(v,label('Макет выше работает без USB. Аппаратный тест временного цвета доступен только после проверки устройства.','micro',True))
        row=put(v,box(6,True));put(row,btn('Проверить устройство',lambda:self.goto(5)));self.hw_once=put(row,btn('Тест: один кадр',lambda:self.hardware(False)));self.hw_run=put(row,btn('Начать сеанс…',lambda:self.hardware(True)));self.hw_stop=put(row,btn('Остановить',self.stop_rgb));self.gate_rgb()
    def gate_rgb(self):
        if self.page!=1 or not hasattr(self,'hw_once'):return
        available=self.master and not self.demo and bool(getattr(self,'pin',None)) and self.can_hw() and not self.rgb_busy()
        self.hw_once.set_sensitive(available); self.hw_run.set_sensitive(self.master and not self.demo and self.rgb_ready and any(self.flags[k] for k in ('theme','rgb_anim','audio')));self.hw_stop.set_sensitive(self.rgb_busy())
    def rgb_busy(self):return bool(getattr(self,'rgb_thread',None) and self.rgb_thread.is_alive())
    def can_hw(self):
        try:from .volatile import test_frame;return True
        except ImportError:return False
    def pick(self,k):
        toggled(self.keybuttons[self.active_key],False);self.active_key=k;toggled(self.keybuttons[k],True);self.keylabel.set_text(NAMES[k])
        r=Gdk.RGBA();r.parse(self.profile['colors'][k]);self.picker.set_rgba(r)
    def color_set(self,val):
        self.profile['colors'][self.active_key]=val;self.paint_view(time.monotonic());self.changed()
    def fill(self):
        val=self.profile['colors'][self.active_key];self.profile['colors']=dict.fromkeys(stock.KEYS,val);self.paint_view(time.monotonic());self.changed('Цвет применён ко всем 81 клавишам локального профиля.')
    def rgb_colors(self,now):
        import math
        colors=self.profile['colors']
        if not self.master:return dict(colors)
        a=self.accent if self.flags['theme'] else None;anim=self.flags['rgb_anim'];audio=self.flags['audio']
        if not (a or anim or audio):return dict(colors)
        result={}
        for i,(k,_) in enumerate(stock.ROWS):
            scale=self.brightness if audio else (0.6+0.4*(.5+.5*math.sin((now-self.origin)*2.1+i*.13)) if anim else 1.)
            result[k]='#%02x%02x%02x'%tuple(max(0,min(255,round(v*scale))) for v in stock.rgb(a or colors[k]))
        return result
    def paint_view(self,now):
        if not self.keybuttons:return
        colors=self.rgb_colors(now)
        if self.rgb_cache!=colors:
            self.keycss.load_from_data('\n'.join(f'#cap{stock.KEYS[k]} {{border-bottom-color:{val};}}' for k,val in colors.items()).encode());self.rgb_cache=colors
    def check_rgb(self):
        try:stock.Engine(stock.Mock()).live(self.rgb_colors(time.monotonic()));self.notify('Кадр для 81 клавиши проверен в симуляторе')
        except Exception as e:self.notify(str(e))
    def stop_rgb(self):
        if getattr(self,'rgb_stop',None):self.rgb_stop.set()
        self.rgb_ready=False;self.gate_rgb()
    def hardware(self,loop=False):
        # No transport is created from startup, demo, persisted settings or an imported profile.
        if self.shutting_down or not self.master or self.demo or not getattr(self,'pin',None) or not self.can_hw():return
        if loop:
            if not self.rgb_ready or not any(self.flags[k] for k in ('theme','rgb_anim','audio')):return
            event=self.rgb_stop
            if not self.confirm('Бирюзовый тестовый цвет появился на клавиатуре?','Начинайте сеанс только если вы увидели тест на своём устройстве. Кадры включённых эффектов будут передаваться до остановки или не более 20 минут.'):return
            if self.master and self.rgb_ready and event is self.rgb_stop and not event.is_set():
                self.rgb_ready=False;self.rgb_begin.set();self.gate_rgb();self.notify('Временный RGB-сеанс включён. Начальный эффект может вернуться после остановки.')
            return
        if self.rgb_busy():return
        fprint=self.pin
        if not self.confirm('Отправить один бирюзовый RGB-кадр?', 'Продолжайте только если это проводная AK820 Pro, плата SG-00239 Ver:02, версия 1.14, USB 0C45:8009. Закройте другие программы управления. На вашем экземпляре результат не проверен. Тест не сохраняется во flash. Отпечаток: '+fprint):return
        if not self.master or self.rgb_busy() or self.pin!=fprint:return
        from .volatile import test_frame
        stop=self.rgb_stop=threading.Event(); begin=self.rgb_begin=threading.Event()
        self.rgb_ready=False;self.rgb_payload=self.rgb_colors(time.monotonic())
        def waiting():
            if not self.closed and self.master and not stop.is_set():
                self.rgb_ready=True;self.gate_rgb();self.notify('Тестовый кадр отправлен. Видели бирюзовый цвет? Включите эффект и нажмите «Начать сеанс».')
            return False
        def done(text):
            if getattr(self,'rgb_stop',None) is stop:
                self.rgb_ready=False
                if not self.closed:self.notify(text);self.gate_rgb()
            return False
        def job():
            grant=None
            try:
                grant=test_frame(fprint,dict.fromkeys(stock.KEYS,'#48ccbc'),stop=stop,approved=True)
                GLib.idle_add(waiting);deadline=time.monotonic()+self.RGB_WAIT_SECONDS
                while not stop.is_set() and not begin.is_set() and time.monotonic()<deadline:stop.wait(.05)
                if begin.is_set():
                    while not stop.is_set():
                        grant.send_frame(dict(self.rgb_payload))
                        if stop.wait(.15):break
                result='Временный RGB-сеанс остановлен' if stop.is_set() or begin.is_set() else 'Окно подтверждения закрыто. Для нового сеанса нужен новый тест.'
            except Exception as e:result='RGB остановлен: '+str(e)
            finally:
                if grant:grant.close()
            GLib.idle_add(done,result)
        self.rgb_thread=threading.Thread(target=job,daemon=True);self.rgb_thread.start();self.gate_rgb()
        self.notify('Отправка одного тестового кадра. Новые кадры не отправятся без подтверждения.')
    def actions(self):
        self.heading('Назначения','Редактор локального профиля. Изменения не перехватывают ввод и не записываются в клавиатуру.')
        columns=put(self.body,box(12,True));p=panel(columns,'Переназначение','КЛАВИШИ',True);m=panel(columns,'Редактор шагов','МАКРОСЫ',True)
        keys=[k for k in stock.KEYS if k!='fn'];physical=combo([NAMES[n]+'  ·  '+n for n in keys]);field(p,'Клавиша',physical)
        self.remap_layer=combo(('Основной','Fn'));field(p,'Слой',self.remap_layer);self.remap_out=combo(list(editor.USAGES));field(p,'Действие',self.remap_out)
        self.remap_mods=self.modifiers(p)
        self.map_state=put(p,label('','micro',True))
        def sel():return keys[physical.get_active()],('fn_remaps' if self.remap_layer.get_active() else 'remaps')
        def show(*_):
            k,l=sel();rec=self.profile[l].get(k)
            if rec:
                dest=next((n for n,v in editor.USAGES.items() if v==rec[2]),None)
                self.remap_out.set_active(list(editor.USAGES).index(dest) if dest else -1)
                for mod,c in self.remap_mods.items():c.set_active(bool(rec[1]&editor.MODIFIERS[mod]))
                self.map_state.set_text('Назначение в этом черновике: '+str(dest or f'HID {rec[2]}'))
            else:
                self.remap_out.set_active(0)
                for c in self.remap_mods.values():c.set_active(False)
                self.map_state.set_text('Для этой клавиши нет локального назначения.')
        def assign():
            k,l=sel();dest=self.remap_out.get_active_text()
            if not dest:return
            new=dict(self.profile[l]);new[k]=[2,sum(editor.MODIFIERS[x] for x,w in self.remap_mods.items() if w.get_active()),editor.USAGES[dest],0]
            try:stock.remap_table(new,l=='fn_remaps');self.profile[l]=new;show();self.changed()
            except (ValueError,stock.ProtocolError):self.notify('Эта клавиша зарезервирована на выбранном слое.')
        def clear():
            k,l=sel();self.profile[l].pop(k,None);show();self.changed()
        rb=put(p,box(6,True));put(rb,btn('Назначить',assign,'cta'));put(rb,btn('Сбросить',clear))
        physical.connect('changed',show);self.remap_layer.connect('changed',show);show()
        rule(p);kn=combo(editor.KNOBS,editor.KNOBS.index(self.profile['knob']));field(p,'Крутилка',kn);kn.connect('changed',lambda w:self.edit_value('knob',w.get_active_text()));put(p,label('Действие крутилки хранится как локальный план.','micro',True))
        slot=combo([f'Макрос {i+1}' for i in range(4)],self.macro_slot);field(m,'Слот',slot);slot.connect('changed',lambda w:self.change_slot(w.get_active()))
        mk=combo(list(editor.USAGES));field(m,'Клавиша',mk);mods=self.modifiers(m)
        delay=Gtk.Entry();delay.set_max_length(4);delay.set_width_chars(5);delay.set_text('100');delay.set_input_purpose(Gtk.InputPurpose.DIGITS);field(m,'Пауза после, мс',delay,'0–5000 мс')
        def add():
            seq=self.profile['macros'][self.macro_slot]
            if len(seq)>=24:return self.notify('Лимит: 24 шага на макрос.')
            value=delay.get_text().strip()
            if not value.isascii() or not value.isdecimal() or int(value)>5000:return self.notify('Введите паузу от 0 до 5000 мс.')
            seq.append(editor.chord(mk.get_active_text(),[k for k,c in mods.items() if c.get_active()],int(value)));self.goto(2);self.changed('Шаг добавлен в локальный макрос')
        put(m,btn('Добавить шаг',add,'cta'))
        timeline=panel(self.body,'Последовательность','ЛОКАЛЬНЫЙ МАКРОС  /  '+str(self.macro_slot+1));seq=self.profile['macros'][self.macro_slot]
        old=self.profile.get('notes',['']*4)[self.macro_slot]
        if old:put(timeline,label(old,'micro',True))
        if not seq:put(timeline,label('Пока нет шагов. Добавьте клавишу, модификаторы и задержку.','muted',True))
        for i,step in enumerate(seq):
            rr=put(timeline,box(9,True));put(rr,label(f'{i+1:02d}','eyebrow-muted'));put(rr,label('+'.join(step['mods']+[step['key']]),'macrostep'),True);put(rr,label(str(step['wait'])+' мс','micro'))
            up=put(rr,btn('↑',lambda i=i:self.step_edit(i,-1),'chip'));up.set_sensitive(i>0);up.set_tooltip_text('Переместить выше')
            down=put(rr,btn('↓',lambda i=i:self.step_edit(i,1),'chip'));down.set_sensitive(i+1<len(seq));down.set_tooltip_text('Переместить ниже')
            put(rr,btn('Удалить',lambda i=i:self.step_edit(i,0),'chip'))
    def change_slot(self,i):self.macro_slot=i;self.goto(2)
    def step_edit(self,i,delta):
        steps=self.profile['macros'][self.macro_slot]
        if delta:steps[i],steps[i+delta]=steps[i+delta],steps[i]
        else:steps.pop(i)
        self.goto(2);self.changed()
    def modifiers(self,p):
        r=put(p,box(5,True));out={}
        for mod in editor.MODIFIERS:out[mod]=put(r,cls(Gtk.ToggleButton(label=mod),'mod-key'))
        return out
    def edit_value(self,key,val):
        self.profile[key]=val;self.changed()
        if key in ('accent','app'):self.host.set_profiles(self.profiles)
    def profiles_ui(self):
        self.heading('Профили','Четыре локальных набора цветов, назначений и макросов. У клавиатуры свой профиль.')
        slots=put(self.body,box(7,True))
        for i,p in enumerate(self.profiles):
            b=put(slots,btn(f'{i+1:02d}  '+(p['name'][:16] or 'Профиль'),lambda i=i:self.choose_slot(i),'chip'),True);toggled(b,i==self.idx)
        p=panel(self.body,'Параметры профиля',str(self.idx+1).zfill(2)+'   /   ЛОКАЛЬНО');name=Gtk.Entry();name.set_max_length(64);name.set_text(self.profile['name']);name.connect('changed',lambda w:self.edit_value('name',w.get_text()));field(p,'Название',name)
        field(p,'Основной акцент',color_button(self.profile['accent'],lambda v:self.edit_value('accent',v)));app=Gtk.Entry();app.set_max_length(128);app.set_placeholder_text('Например, kitty');app.set_text(self.profile['app']);app.connect('changed',lambda w:self.edit_value('app',w.get_text()));field(p,'Класс окна Hyprland',app)
        self.flag(p,'autoprofile',True);rule(p)
        r=put(p,box(7,True));put(r,btn('Сохранить профили',self.save,'cta'));put(r,btn('Импорт JSON…',self.import_profile));put(r,btn('Экспорт JSON…',self.export_profile))
        put(p,label('Импорт заменяет только выбранный локальный слот после подтверждения. Ничего не передаётся на USB.','micro',True))
    def choose_slot(self,i):
        self.idx=i;self.goto(3);self.notify('Выбран локальный профиль '+self.profile['name'])
    def save(self):
        if self.profile_error and not self.confirm('Заменить повреждённый файл профилей?','Ранее его не удалось прочитать. Сохранение запишет текущий набор вместо прежнего файла.'):return
        try:editor.save(self.profiles,self.idx);self.profile_error='';self.dirty=False;self.update_profile_note();self.notify('Профили сохранены на этом компьютере')
        except Exception as e:self.notify(str(e))
    def import_profile(self):
        path=self.choose('Импорт локального профиля','*.json')
        if path:
            try:
                p=editor.validated(editor.read_json(path))
                if self.confirm('Заменить выбранный черновик?',f'Слот {self.idx+1}: «{self.profile["name"]}» → «{p["name"]}». Другие профили не изменятся.'):
                    self.profiles[self.idx]=p;self.host.set_profiles(self.profiles);self.goto(3);self.changed('Профиль импортирован в редактор; сохраните его на диск.')
            except Exception as e:self.notify('Импорт отменён: '+str(e))
    def export_profile(self):
        path=self.choose('Экспорт локального профиля','*.json',True,'ak820-profile.json')
        if path:
            try:editor.write_json(path,editor.validated(self.profile));self.notify('Профиль экспортирован: '+Path(path).name)
            except Exception as e:self.notify(str(e))
    def settings(self):
        self.heading('Настройки','Ни один источник не включается автоматически. Общий выключатель останавливает все источники и вывод RGB.')
        cols=put(self.body,box(12,True));a=panel(cols,'Медиаданные','ИСТОЧНИКИ',True);b=panel(cols,'Рабочий стол','СИНХРОНИЗАЦИЯ',True)
        for k in ('music','art','animation','visualizer','lyrics','stats'):self.flag(a,k,True)
        for k in ('theme','autoprofile','rgb_anim','audio'):self.flag(b,k,True)
        rule(b);put(b,label('Источник действует только при включённом общем переключателе. Данные остаются на компьютере.','micro',True))
        p=panel(self.body,'Окно и системный трей','ПОВЕДЕНИЕ ПРИ ЗАКРЫТИИ')
        field(p,'Оставлять в фоне при закрытии',sw(self.hide_on_close,self.set_window_pref),'Только пока доступен трей Waybar / KDE. Автозапуск не включается.')
        self.tray_note=put(p,label(self.tray_description(),'micro',True))
        put(p,btn('Полностью выйти',self.request_exit))
        put(p,btn('Обновления приложения',lambda:self.goto(6)))
    def updates(self):
        self.heading('Обновления','Стабильные выпуски AK820 Studio для Arch Linux. Не является обновлением прошивки клавиатуры.')
        p=panel(self.body,'Версия приложения','ПРОГРАММНОЕ ОБЕСПЕЧЕНИЕ')
        top=put(p,box(8,True));put(top,label('AK820 Stock Studio','section'),True);put(top,label('v'+__version__,'tag'))
        self.update_status=put(p,label('','section',True));self.update_message=put(p,label('','muted',True));self.update_message.set_max_width_chars(74)
        self.update_progress=put(p,Gtk.ProgressBar());self.update_progress.set_no_show_all(True)
        self.update_step=put(p,label('','mono',True));self.update_step.set_max_width_chars(74)
        actions=put(p,box(7,True))
        self.check_btn=put(actions,btn('Проверить обновления',self.check_update))
        self.install_btn=put(actions,btn('Обновить',self.install_update,'cta'))
        self.restart_btn=put(actions,btn('Перезапустить Studio',self.restart_update,'cta'))
        self.install_btn.set_no_show_all(True);self.restart_btn.set_no_show_all(True)
        n=panel(self.body,'Что нового');self.update_notes=put(n,label('','muted',True));self.update_notes.set_max_width_chars(84)
        self.update_notes.set_selectable(True)
        p=panel(self.body,'Установка без выбора файла')
        put(p,label('По кнопке «Обновить» автоматически загружается пакет и проверяются контрольные суммы. Подтвердите системную авторизацию, если появится запрос. Затем перезапустите Studio. Сохранённые профили не удаляются. Прошивка и настройки самой клавиатуры не обновляются.','micro',True))
        self.update_view=True;self.render_update()
    def render_update(self):
        if self.page!=6 or not self.update_view:return
        st=self.update_state;r=self.update_release
        titles={'idle':'Проверить стабильный выпуск','checking':'Проверяем GitHub…','current':'Установлена актуальная версия','available':'Доступно обновление','stopping':'Останавливаем синхронизацию…','installing':'Устанавливаем обновление…','installed':'Обновление установлено','error':'Не удалось завершить операцию'}
        self.update_status.set_text(titles.get(st,st))
        self.update_message.set_text(self.update_detail)
        self.update_step.set_text(self.update_log)
        self.update_notes.set_text(r.notes or 'Описание релиза отсутствует.' if r and not r.current else 'Примечания появятся после проверки новой версии.')
        busy=st in ('checking','stopping','installing')
        self.check_btn.set_sensitive(not busy and st!='installed')
        if busy:self.update_progress.show();self.update_progress.pulse()
        else:self.update_progress.hide()
        if st=='available':
            self.install_btn.set_label('Обновить до '+r.version);self.install_btn.show()
            self.install_btn.set_sensitive(not self.demo and update.install_available())
            self.install_btn.set_tooltip_text('Требуется установка пакета AK820 Studio и polkit' if not update.install_available() else 'Загрузка, проверка и установка через системный пакетный менеджер')
        else:self.install_btn.hide()
        if st=='installed':self.restart_btn.show()
        else:self.restart_btn.hide()
    def update_progress_line(self,line):
        if not self.closed and self.update_state=='installing':
            self.update_log=line;self.render_update()
        return False
    def check_update(self):
        if self.shutting_down or self.update_state in ('checking','stopping','installing','installed'):return
        self.update_state='checking';self.update_detail='GitHub · проверка стабильного релиза';self.update_release=None;self.update_log='';self.render_update()
        def job():
            try:r=update.request_metadata(__version__);result=None
            except Exception as e:r=None;result=str(e)
            def done():
                if self.closed or self.shutting_down:return False
                self.update_release=r
                if result is not None:self.update_state='error';self.update_detail='Не удалось проверить GitHub: '+result[:240]
                elif r.current:self.update_state='current';self.update_detail='Установлена версия '+__version__+'. Более новой стабильной версии нет.'
                else:
                    self.update_state='available';self.update_detail=f'Версия {r.version} · {r.size/1048576:.1f} МБ'
                    if not update.install_available():self.update_detail+=' · Установка доступна после пакетной установки Studio с polkit.'
                self.render_update()
                return False
            GLib.idle_add(done)
        self.update_thread=threading.Thread(target=job,daemon=True);self.update_thread.start()
    def install_update(self):
        if self.shutting_down or self.demo or self.update_state!='available' or not self.update_release or not update.install_available():return
        if self.master or self.rgb_busy():
            if not self.confirm('Остановить синхронизацию и обновить Studio?','Перед обновлением входы и временная RGB-передача будут выключены. Прошивка не изменится.'):return
        self.update_state='stopping';self.update_detail='Дожидаемся завершения фоновых операций. Затем может появиться системный запрос авторизации.';self.update_log=''
        self.stop_rgb();self.master_switch.set_active(False);self.host.set_enabled(False,False,False,False)
        self.render_update();self.prepare_update()
    def prepare_update(self):
        if self.closed or self.shutting_down or self.update_state!='stopping':return False
        if self.rgb_busy() or (self.query_thread and self.query_thread.is_alive()) or not self.host.audio.quiescent():
            GLib.timeout_add(75,self.prepare_update);return False
        version=self.update_release.version;self.update_state='installing';self.update_detail='Если появится системный запрос, подтвердите установку. Программа проверит и установит пакет автоматически.';self.render_update()
        def job():
            err=None
            try:update.install(version,lambda line:GLib.idle_add(self.update_progress_line,line))
            except Exception as e:err=str(e)
            def done():
                if self.closed:return False
                if err is None:
                    self.update_state='installed';self.update_detail='Версия '+version+' установлена. Для применения перезапустите Studio.'
                    self.update_log='';self.notify('Обновление установлено · требуется перезапуск')
                else:self.update_state='error';self.update_detail=err[:300];self.notify('Обновление не завершено')
                self.render_update();return False
            GLib.idle_add(done)
        self.update_thread=threading.Thread(target=job,daemon=True);self.update_thread.start();return False
    def restart_update(self):
        if self.update_state!='installed' or self.shutting_down:return
        if not os.access(update.LAUNCHER,os.X_OK):self.notify('Не найден системный запуск Studio. Закройте приложение и откройте его из меню.');return
        self.restart_requested=True;self.request_exit()
        if not self.shutting_down:self.restart_requested=False
    def diag(self):
        self.heading('Диагностика','Пассивная проверка USB-дескрипторов. Никаких команд устройству при поиске.')
        p=panel(self.body,'Подключение','USB   /   FAMILY B');self.diagline=put(p,label(getattr(self,'scan_note','Подключите клавиатуру кабелем и запустите проверку.'),'muted',True))
        put(p,btn('Проверить USB',self.probe,'cta'));put(p,label('Ожидаемая ревизия: 0C45:8009  ·  0114','mono'))
        c=panel(self.body,'Границы доступа')
        for name,caption in [('Дисплей','Предпросмотр и экспорт GIF доступны. Передача во flash заблокирована.'),('Цвет','Макет доступен всегда. Тест временного RGB требует отдельного согласия.'),('Профили и макросы','Локальные черновики и JSON; аппаратные таблицы не записываются.'),('Прошивка','Обновление, снятие защиты и служебные команды отсутствуют.')]:
            field(c,name,label(caption,'micro',True))
    def probe(self):
        try:
            old=getattr(self,'pin',None);d=stock.diagnose();ports=d.get('ports',[]);self.pin=None
            if len(ports)==1 and d.get('status') in ('capture-match','descriptor-candidate'):
                cand=ports[0];self.pin=cand['fingerprint'];s='Найден USB-кандидат: '+cand['port']+'. Отпечаток: '+self.pin[:16]+'…'
            else:s='Однозначное совпадение не найдено. Проверьте кабель и режим USB.'
            if old and self.pin!=old:self.stop_rgb()
            self.scan_note=s;self.diagline.set_text(s);self.notify('Пассивная проверка завершена; USB-команды не отправлялись.')
        except Exception as e:self.notify('Ошибка чтения дескрипторов: '+str(e))
    def query(self,now):
        if self.shutting_down or self.pending or not self.master:return
        flags=dict(self.flags);slow=now>=self.next_data;read_uri=slow and not self.demo and flags['music'];read_stats=slow and flags['stats'];theme=any(flags[k] for k in ('theme','autoprofile','audio'))
        if not (read_uri or read_stats or theme):return
        if read_uri or read_stats:self.next_data=now+1.
        self.pending=True;g=self.generation
        def worker():
            state=values=frame=error=None
            try:
                if read_uri:
                    state=self.music.read_player()
                    if state and state.get('art_url'):
                        uri=state.pop('art_url')
                        if flags['art']:state['art_image']=self.music.read_cover(uri)
                if read_stats:values=self.stats.read()
                if theme:frame=self.host.poll(now)
            except Exception as e:error=str(e)
            def finish():
                self.pending=False
                if self.closed or not self.master or g!=self.generation:return False
                if error:self.notify(error);return False
                if state is not None:self.state=state;self.updated=now
                if values is not None:self.values=values
                if frame:
                    self.accent=frame.accent if self.flags['theme'] else None;self.brightness=frame.brightness
                    if frame.profile is not None and self.flags['autoprofile'] and self.idx!=frame.profile:self.idx=frame.profile;self.goto(self.page);self.notify('Автопрофиль: '+self.profile['name'])
                return False
            GLib.idle_add(finish)
        self.query_thread=threading.Thread(target=worker,daemon=True);self.query_thread.start()
    def tick(self):
        if self.closed or self.shutting_down:return False
        now=time.monotonic()
        interval=.12 if self.flags['audio'] else .35 if self.flags['theme'] else 1.
        if self.master and now-self.last_query>=interval:
            self.last_query=now;self.query(now)
        if self.win.get_visible() and self.page==0:self.update_preview(now)
        if self.win.get_visible() and self.page==1 and now-self.last_palette>=.12:self.last_palette=now;self.paint_view(now);self.gate_rgb()
        if self.win.get_visible() and self.page==6 and self.update_state in ('checking','stopping','installing'):self.update_progress.pulse()
        if self.rgb_busy():
            if not self.master:self.stop_rgb()
            else:self.rgb_payload=self.rgb_colors(now)
        return True
    def smoke(self):
        for i in range(len(PAGES)):self.goto(i)
        self.goto(0);print('GTK: '+str(len(PAGES))+' pages loaded, no device I/O.');self.win.destroy();return False
    def pref_path(self):return editor.config().with_name('window.json')
    def load_window_pref(self):
        try:
            data=editor.read_json(self.pref_path(),4096);v=data.get('hide_on_close')
            return v if type(v) is bool else True
        except (OSError,ValueError,AttributeError):return True
    def set_window_pref(self,value):
        self.hide_on_close=bool(value)
        try:editor.write_json(self.pref_path(),{'hide_on_close':self.hide_on_close})
        except OSError as e:self.notify('Не удалось сохранить настройку окна: '+str(e))
        if self.tray_note:self.tray_note.set_text(self.tray_description())
    def tray_description(self):
        if self.tray is not None and self.tray.ready:
            return 'Трей доступен. Щёлкните по значку для возврата; меню содержит полный выход.' if self.hide_on_close else 'Трей доступен; кнопка закрытия полностью завершает программу.'
        return 'Трей не найден. При закрытии программа полностью завершится; фоновый процесс не останется.'
    def tray_changed(self,ready):
        if self.closed or self.shutting_down:return
        if self.tray_note:self.tray_note.set_text(self.tray_description())
        if not ready and not self.win.get_visible():
            self.restore();self.notify('Трей недоступен. Окно восстановлено.')
    def restore(self):
        if self.closed or self.shutting_down:return False
        self.win.show();self.win.deiconify();self.win.present();self.last_stamp=None
        return False
    def before_close(self,*_):
        if self.shutting_down:return True
        if self.update_state in ('stopping','installing'):
            self.notify('Дождитесь завершения установки; закрытие временно недоступно.');return True
        if self.hide_on_close and self.tray and self.tray.ready:
            self.win.hide()
            return True
        self.request_exit()
        return True
    def request_exit(self,force=False):
        if self.closed or self.shutting_down:return False
        self.restore()
        if self.update_state in ('stopping','installing'):
            self.goto(6);self.notify('Дождитесь завершения установки; полный выход временно недоступен.');return False
        if self.dirty and not force and not self.confirm('Закрыть без сохранения?', 'В редакторе есть изменения. Чтобы записать их на диск, нажмите «Отмена» и откройте «Профили».'):return False
        self.shutting_down=True;self.stop_rgb();self.master_switch.set_active(False)
        self.host.set_enabled(False,False,False,False)
        self.notify('Завершаем фоновые операции…')
        self.win.set_sensitive(False)
        self.finish_shutdown()
        return False
    def finish_shutdown(self):
        if self.rgb_busy() or (self.query_thread and self.query_thread.is_alive()) or not self.host.audio.quiescent():
            GLib.timeout_add(50,self.finish_shutdown)
        else:self.win.destroy()
        return False
    def close(self,*_):
        if self.closed:return False
        self.closed=True;self.shutting_down=True;self.master=False;self.generation+=1
        if getattr(self,'rgb_stop',None):self.rgb_stop.set()
        self.host.set_enabled(False,False,False,False)
        if self.tray:self.tray.close()
        if hasattr(self,'timer') and GLib.MainContext.default().find_source_by_id(self.timer):GLib.source_remove(self.timer)
        if self.application:self.application.quit()
        elif Gtk.main_level()>0:Gtk.main_quit()
        return False

def main(argv=None):
    ap=argparse.ArgumentParser(description='AK820 Studio — local stock-firmware companion')
    ap.add_argument('--demo',action='store_true',help='Use original example metadata, without a media-player connection')
    ap.add_argument('--smoke',action='store_true',help='Construct all pages and quit')
    args=ap.parse_args(argv)
    flags=Gio.ApplicationFlags.NON_UNIQUE if args.demo or args.smoke else Gio.ApplicationFlags.FLAGS_NONE
    application=Gtk.Application(application_id='io.github.mrquster.AK820StockStudio',flags=flags)
    def activate(g):
        current=getattr(g,'studio',None)
        if current and not current.closed:current.restore()
        else:
            g.studio=App(args,application=g)
            for sig in (signal.SIGINT,signal.SIGTERM):
                GLib.unix_signal_add(GLib.PRIORITY_DEFAULT,sig,lambda:g.studio.request_exit(force=True))
    application.connect('activate',activate)
    result=application.run(['ak820-stock-studio'])
    if getattr(getattr(application,'studio',None),'restart_requested',False):
        os.execv(update.LAUNCHER,[update.LAUNCHER])
    return result
