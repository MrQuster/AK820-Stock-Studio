# Build from the extracted source bundle, next to ak820_stock/ and packaging/.
pkgname=ak820-stock-studio
pkgver=0.3.4
pkgrel=1
pkgdesc='Native AK820 Pro stock companion: local music display, profiles and passive diagnostics'
url='https://github.com/MrQuster/AK820-Stock-Studio'
arch=('x86_64')
license=('GPL-2.0-or-later' 'MIT')
depends=('python' 'python-gobject' 'gtk3' 'python-pillow' 'ttf-dejavu' 'polkit')
optdepends=('hyprland: focused window and native theme integration' 'libpulse: optional audio monitor')
options=('!strip' '!debug')
source=()
sha256sums=()
package() {
  /usr/bin/python3 -I "$startdir/packaging/install-tree.py" --source "$startdir" --root "$pkgdir"
}
