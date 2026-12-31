"""GTK chooser fallback without thumbnail/icon decoding.

The packaged, trusted SVG probe tests the same GdkPixbuf backend used by native
GTK choosers. Restricted desktops can refuse that loader. No global environment
or sandbox settings are changed; the fallback uses text/tree widgets and raw
RGB pixels only.
"""
from functools import lru_cache
from fnmatch import fnmatchcase
from pathlib import Path
from urllib.parse import urlsplit,unquote
import os,re,stat
from gi.repository import Gtk,Gdk,GdkPixbuf,GLib,Pango

@lru_cache(maxsize=4)
def probe_icons(path):
    try:return bool(GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path),16,16,True))
    except (GLib.Error,OSError,ValueError,RuntimeError):return False

def native_dialogs_available():
    if os.environ.get('AK820_SAFE_PICKER')=='1':return False
    installed=Path('/usr/share/icons/hicolor/scalable/apps/ak820-stock-studio.svg')
    source=Path(__file__).resolve().parents[1]/'packaging/icon.svg'
    return probe_icons(installed if installed.is_file() else source)

def patterns(value):
    return (value,) if isinstance(value,str) else tuple(value or ())
def matches(path,filters):
    return not filters or any(fnmatchcase(path.name.casefold(),pattern.casefold()) for pattern in filters)

def local_path(text,folder):
    if not text or len(text)>4096 or '\0' in text:raise ValueError('Введите локальный путь к файлу.')
    if text.startswith('file:'):
        uri=urlsplit(text)
        if uri.scheme!='file' or uri.netloc not in ('','localhost') or uri.query or uri.fragment:raise ValueError('Поддерживаются только локальные файлы.')
        text=unquote(uri.path)
    if '\0' in text or not text:raise ValueError('Некорректный путь.')
    p=Path(text).expanduser()
    return p if p.is_absolute() else folder/p

def readable_name(name):
    try:name.encode('utf-8');return True
    except UnicodeEncodeError:return False

class PathPicker:
    def __init__(self,parent,title,pattern=None,save=False,name='',initial=None):
        self.save=save;self.filters=patterns(pattern);self.suggested=Path(name).name if name else ''
        self.armed=None;self.folder=Path.home();self.refreshing=False
        self.d=Gtk.Dialog(title=title,transient_for=parent,modal=True);self.d.set_name('ak820-local-picker');self.d.set_default_size(680,460)
        self.d._ak820_picker=self
        self.d.add_buttons('Отмена',Gtk.ResponseType.CANCEL,'Сохранить' if save else 'Открыть',Gtk.ResponseType.OK)
        self.ok=self.d.get_widget_for_response(Gtk.ResponseType.OK);self.d.set_default_response(Gtk.ResponseType.OK)
        body=self.d.get_content_area();body.set_border_width(16);body.set_spacing(10)
        hint=Gtk.Label(label='Совместимый выбор файла · без миниатюр',xalign=0);hint.get_style_context().add_class('eyebrow-muted');body.add(hint)
        nav=Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,spacing=6);body.pack_start(nav,False,False,0)
        for text,dest in (('На уровень выше',lambda:self.folder.parent),('Домой',Path.home),('Загрузки',self.downloads)):
            b=Gtk.Button(label=text);b.connect('clicked',lambda _,fn=dest:self.go(fn()));nav.pack_start(b,False,False,0)
        self.location=Gtk.Label(xalign=0);self.location.set_ellipsize(Pango.EllipsizeMode.MIDDLE);self.location.get_style_context().add_class('mono');body.add(self.location)
        self.store=Gtk.ListStore(str,str,str,str,bool)
        self.tree=Gtk.TreeView(model=self.store)
        self.tree.get_style_context().add_class('ak820-file-list')
        palette=Gtk.CssProvider();palette.load_from_data(b'treeview.ak820-file-list.view {background-color:#1c2027;color:#f4f1ec;} treeview.ak820-file-list.view:selected {background-color:#513a31;color:#ffdbca;}')
        self.tree.get_style_context().add_provider(palette,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION+1)
        self.tree.set_headers_visible(True);self.tree.set_enable_search(True);self.tree.set_search_column(0)
        for i,title in enumerate(('Название','Тип','Размер')):
            renderer=Gtk.CellRendererText();renderer.set_property('ellipsize',Pango.EllipsizeMode.END)
            col=Gtk.TreeViewColumn(title,renderer,text=i);col.set_resizable(True);col.set_expand(i==0);self.tree.append_column(col)
        selection=self.tree.get_selection();selection.connect('changed',self.selected)
        self.tree.connect('row-activated',self.activated)
        area=Gtk.ScrolledWindow();area.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC);area.set_min_content_height(180);area.add(self.tree);body.pack_start(area,True,True,0)
        title=Gtk.Label(label='Путь к файлу или папке',xalign=0);body.add(title)
        self.entry=Gtk.Entry();self.entry.set_name('ak820-local-path');self.entry.set_max_length(4096);self.entry.set_placeholder_text('Например, ~/Downloads/photo.png');self.entry.set_activates_default(True);self.entry.get_accessible().set_name('Путь к файлу или папке')
        self.entry.connect('changed',lambda *_:self.disarm());body.add(self.entry)
        self.status=Gtk.Label(xalign=0);self.status.set_line_wrap(True);self.status.set_max_width_chars(76);self.status.get_style_context().add_class('micro');body.add(self.status)
        self.go(initial or self.downloads());body.show_all();self.entry.grab_focus()
    @staticmethod
    def downloads():
        home=Path.home()
        try:
            path=GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)
            if path and Path(path).is_dir():return Path(path)
        except (GLib.Error,OSError):pass
        return home/'Downloads' if (home/'Downloads').is_dir() else home
    def disarm(self):
        self.armed=None;self.ok.set_label('Сохранить' if self.save else 'Открыть')
    def set_path(self,p):self.entry.set_text(str(p))
    def go(self,folder):
        try:
            folder=Path(folder).expanduser().resolve(strict=True)
            if not folder.is_dir():raise ValueError('Это не папка.')
            rows=[];truncated=False
            with os.scandir(folder) as entries:
                for i,e in enumerate(entries):
                    if i>=3000:truncated=True;break
                    if e.name.startswith('.') or not readable_name(e.name):continue
                    try:
                        isdir=e.is_dir()
                        if not isdir and (not e.is_file() or not matches(Path(e.name),self.filters)):continue
                        if isdir:typ='Папка';size=''
                        else:
                            typ='Файл';n=e.stat().st_size;size=f'{n} Б' if n<1024 else f'{n/1024:.0f} КБ' if n<1024**2 else f'{n/1024**2:.1f} МБ'
                        rows.append((e.name,typ,size,e.path,isdir))
                    except OSError:continue
            rows.sort(key=lambda r:(not r[4],r[0].casefold()))
            self.refreshing=True;self.store.clear()
            for row in rows:self.store.append(row)
            self.folder=folder;self.location.set_text(str(folder))
            self.set_path(folder/self.suggested if self.save and self.suggested else folder)
            formats=', '.join(self.filters) or 'Все файлы'
            self.status.set_text(formats+(' · список ограничен; путь можно ввести вручную' if truncated else ''))
        except (OSError,ValueError,RuntimeError) as e:self.status.set_text('Не удалось открыть папку: '+str(e))
        finally:self.refreshing=False
    def selected(self,selection):
        if self.refreshing:return
        model,it=selection.get_selected()
        if it is not None:self.set_path(model.get_value(it,3))
    def activated(self,tree,path,column):
        it=self.store.get_iter(path);target=self.store.get_value(it,3)
        if self.store.get_value(it,4):self.go(target)
        else:self.set_path(target);self.d.response(Gtk.ResponseType.OK)
    def result(self):
        try:
            p=local_path(self.entry.get_text(),self.folder)
            if p.is_dir():self.go(p);return None
            if self.save:
                if not p.suffix and len(self.filters)==1 and re.fullmatch(r'\*\.[A-Za-z0-9]+',self.filters[0]):p=p.with_suffix(self.filters[0][1:]);self.set_path(p)
                if not matches(p,self.filters):raise ValueError('Выберите имя с подходящим расширением.')
                if not p.parent.is_dir():raise ValueError('Папка назначения не найдена.')
                if p.exists() or p.is_symlink():
                    if p.is_symlink() or not stat.S_ISREG(p.stat().st_mode):raise ValueError('Этот объект нельзя заменить.')
                    if self.armed!=p:
                        self.armed=p;self.status.set_text('Файл существует. Нажмите «Заменить» для подтверждения.');self.ok.set_label('Заменить');return None
            else:
                if not p.is_file():raise ValueError('Обычный локальный файл не найден.')
                if not matches(p,self.filters):raise ValueError('Формат файла не соответствует этому диалогу.')
            return str(p)
        except (ValueError,OSError,RuntimeError) as e:self.status.set_text(str(e));return None
    def run(self):
        try:
            while self.d.run()==Gtk.ResponseType.OK:
                result=self.result()
                if result is not None:return result
            return None
        finally:self.d.destroy()

def choose_file(parent,title,pattern=None,save=False,name=''):
    if native_dialogs_available():
        d=None
        try:
            d=Gtk.FileChooserDialog(title=title,transient_for=parent,action=Gtk.FileChooserAction.SAVE if save else Gtk.FileChooserAction.OPEN)
            d.add_buttons('Отмена',Gtk.ResponseType.CANCEL,'Сохранить' if save else 'Открыть',Gtk.ResponseType.OK)
            filters=patterns(pattern)
            if filters:
                f=Gtk.FileFilter();f.set_name(', '.join(filters))
                for x in filters:f.add_pattern(x);f.add_pattern(x.upper())
                d.add_filter(f)
            if save:d.set_do_overwrite_confirmation(True);d.set_current_name(name)
            return d.get_filename() if d.run()==Gtk.ResponseType.OK else None
        except (GLib.Error,RuntimeError,OSError):pass
        finally:
            if d is not None:d.destroy()
    return PathPicker(parent,title,pattern,save,name).run()

class HexColor(Gtk.Box):
    """Simple color field requiring an explicit valid apply; no color dialog."""
    def __init__(self,value,callback):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL,spacing=5)
        self.callback=callback;self.value=value
        self.sample=Gtk.Image();self.pack_start(self.sample,False,False,0)
        self.entry=Gtk.Entry();self.entry.set_width_chars(8);self.entry.set_max_length(7);self.entry.set_placeholder_text('#RRGGBB');self.entry.get_accessible().set_name('Цвет HEX #RRGGBB')
        self.pack_start(self.entry,False,False,0)
        self.apply_btn=Gtk.Button(label='OK');self.apply_btn.get_accessible().set_name('Применить цвет');self.apply_btn.set_tooltip_text('Применить #RRGGBB')
        self.pack_start(self.apply_btn,False,False,0);self.apply_btn.connect('clicked',lambda _:self.apply());self.entry.connect('activate',lambda _:self.apply())
        self.entry.connect('changed',lambda *_:self.refresh_valid());self.get_accessible().set_name('Выбор цвета HEX')
        self.set_text(value);self.show_all()
    def refresh_valid(self):
        valid=bool(re.fullmatch(r'#[0-9a-fA-F]{6}',self.entry.get_text()))
        self.apply_btn.set_sensitive(valid);self.entry.set_tooltip_text('Введите #RRGGBB' if not valid else 'Нажмите OK или Enter');return valid
    def set_text(self,value):
        self.value=value.lower();self.entry.set_text(self.value)
        data=bytes.fromhex(self.value[1:])*24*24
        pb=GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(data),GdkPixbuf.Colorspace.RGB,False,8,24,24,24*3)
        self.sample.set_from_pixbuf(pb);self.refresh_valid()
    def set_rgba(self,rgba):
        self.set_text('#%02x%02x%02x'%tuple(round(x*255) for x in (rgba.red,rgba.green,rgba.blue)))
    def get_rgba(self):
        rgba=Gdk.RGBA();rgba.parse(self.value);return rgba
    def apply(self):
        if not self.refresh_valid():return
        self.set_text(self.entry.get_text());self.callback(self.value)

