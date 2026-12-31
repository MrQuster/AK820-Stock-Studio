"""Install only the maintained stock companion. No privileged hooks, no hardware ACLs."""
from pathlib import Path
import argparse
import os
import shutil

def put(source, destination, mode=0o644):
    source, destination = Path(source), Path(destination)
    if not source.is_file() or source.is_symlink():
        raise ValueError(f"Not a regular distribution file: {source}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
    os.chmod(destination, mode)

def install(src, root):
    src, usr = Path(src).resolve(), Path(root).resolve() / 'usr'
    if usr == Path('/usr'):
        raise ValueError("Use pacman to install system-wide; a staging root is required.")
    for path in sorted((src / 'ak820_stock').glob('*.py')):
        put(path, usr / 'lib/ak820-stock-studio/ak820_stock' / path.name)
    for name in ('ak820-stock-studio','ak820-stockctl','ak820-stock-theme-preview'):
        put(src/'packaging/launch.py', usr/'bin'/name, 0o755)
    put(src/'packaging/update_helper.py',usr/'lib/ak820-stock-studio/ak820-update-helper',0o755)
    put(src/'packaging/update.policy',usr/'share/polkit-1/actions/io.github.mrquster.AK820StockStudio.update.policy')
    put(src/'packaging/ak820-stock-studio.desktop', usr/'share/applications/ak820-stock-studio.desktop')
    put(src/'packaging/icon.svg', usr/'share/icons/hicolor/scalable/apps/ak820-stock-studio.svg')
    for scale in (16,24,32,48,64,128,256):
        put(src/'packaging/icons'/f'{scale}.png', usr/f'share/icons/hicolor/{scale}x{scale}/apps/ak820-stock-studio.png')
    put(src/'packaging/icons/ak820-stock-studio-symbolic.svg',usr/'share/icons/hicolor/scalable/apps/ak820-stock-studio-symbolic.svg')
    for name in ('LICENSE','NOTICE','evidence/igor-LICENSE.txt','evidence/deddroid-MIT.txt'):
        put(src/name, usr/'share/licenses/ak820-stock-studio'/Path(name).name)
    for name in ('README.md','README.ru.md','docs/CAPABILITIES.md','docs/UPDATER.md','docs/COMPATIBILITY.md'):
        put(src/name, usr/'share/doc/ak820-stock-studio'/name)
    for p in sorted((src/'packaging/theme-examples').glob('*')):
        if p.is_file(): put(p, usr/'share/doc/ak820-stock-studio/theme-examples'/p.name)
    if (src/'docs/THEME.ru.md').is_file():
        put(src/'docs/THEME.ru.md', usr/'share/doc/ak820-stock-studio/docs/THEME.ru.md')
    for p in sorted((src/'packaging/optional').glob('*.rules')):
        put(p, usr/'share/doc/ak820-stock-studio/optional'/p.name)
    put(src/'evidence/MEDIA-1.14.md', usr/'share/doc/ak820-stock-studio/evidence/MEDIA-1.14.md')
    p=src/'evidence/STOCK-EVIDENCE.md'
    put(p, usr/'share/doc/ak820-stock-studio/evidence'/p.name)

if __name__ == '__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--source', type=Path, required=True); p.add_argument('--root', type=Path, required=True)
    a=p.parse_args(); install(a.source,a.root)
