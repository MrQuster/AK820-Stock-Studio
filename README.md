# AK820 Stock Studio

Native GTK3 companion for Arch Linux / Hyprland and wired AJAZZ AK820 Pro stock firmware 1.14. Local music display, per-key lighting studio, profile editor and optional system-tray session. No replacement firmware or vendor Windows program.

[Русская версия документации](README.ru.md)

![Actual GTK display preview](evidence/ui/01-display.png)

## Install on Arch Linux x86_64

    sh -c 'set -eu; d=$(mktemp -d); trap "rm -rf -- \"$d\"" EXIT; cd "$d"; curl -fsSL --proto "=https" --proto-redir "=https" "https://github.com/MrQuster/AK820-Stock-Studio/releases/download/v0.3.4/install-AK820.sh" -o install-AK820.sh; curl -fsSL --proto "=https" --proto-redir "=https" "https://github.com/MrQuster/AK820-Stock-Studio/releases/download/v0.3.4/SHA256SUMS" -o sums; grep -E "^[0-9a-f]{64}  install-AK820[.]sh$" sums > installer.sha256; test "$(wc -l < installer.sha256)" -eq 1; sha256sum -c --strict installer.sha256; sh ./install-AK820.sh'

The script downloads the exact version and checks SHA-256 and package identity before asking pacman to install. You can inspect the downloaded script or compare its SHA-256 with the release notes first. Run as a normal user. Alternatively download the package, then:

    sudo pacman -U ./ak820-stock-studio-0.3.4-1-x86_64.pkg.tar.zst

Launch AK820 Studio from the application menu or run:

    ak820-stock-studio
    ak820-stock-studio --demo  # synthetic metadata, no device

### If Arch cannot open its standard file or color chooser
Studio first checks that the system can decode its bundled icon. On a restricted desktop it uses a local list of folders and files (or a path you paste) instead of requiring an icon/thumbnail service. Local imports never send a file to USB by themselves; preview it, then explicitly confirm the physical transfer separately. The fallback color input accepts `#RRGGBB` and changes nothing until a valid value is applied. The normal chooser is preserved on healthy desktops. You can test the fallback explicitly with `AK820_SAFE_PICKER=1 ak820-stock-studio`. No system sandbox is disabled.

## Updating the application

Open Updates in AK820 Studio, check the latest stable release, then click Install Update. The app stops synchronization, requests the normal system administrator authorization, verifies and installs only the exact newer release package, and offers Restart Studio after installation. The OS does not reboot; firmware is never part of the update. The first migration from versions without this button can use the curl command above. See [update safety](docs/UPDATER.md).

## Features

- Display: smooth 128×128 **local** preview, MPRIS metadata/progress and local artwork, manually selected LRC lyrics, telemetry, photo/GIF import and export. The dedicated manual Send action writes a selected image or GIF once to the keyboard’s stored animation slot after device identification and explicit final confirmation, only on the exact supported wired model. It overwrites the previous slot. Music/lyrics/CPU/GPU previews do not stream to the keyboard or write in the background. See [manual upload and limitations](evidence/MEDIA-1.14.md).
- Lighting: theme colors from Matugen/Pywal, Hyprland window profiles, per-key drafts, animated color and audio-level previews. An optional experimental temporary RGB stream for the matching wired 1.14 revision requires passive identification and two explicit confirmations. It never saves settings to flash.
- Local profiles, Fn/key assignment drafts, knob plan and macro editor: no physical remapping or host input automation.
- Tray: closing the window hides it while the enabled sources run if tray support is available and enabled. Click its icon or launch the same app to restore. Exit stops the app and workers; master off stops synchronization and RGB without exiting. Without a tray, close exits instead. No automatic startup.
- No changes to device firmware/bootloader, receiver, Bluetooth, system-wide device permissions or input events. The optional narrowly scoped udev example is documentation only, not installed.

See [capabilities](docs/CAPABILITIES.md), [theme integration](docs/THEME.ru.md) and [protocol evidence](evidence/STOCK-EVIDENCE.md) and [other AK820 models](docs/COMPATIBILITY.md). Hardware was not connected for software testing. The standalone optional theme preview service is independent and never started or installed automatically.

## Build and remove

Install base-devel and dependencies listed in PKGBUILD and run makepkg -si from the extracted source folder.

    ak820-stockctl info
    ak820-stockctl probe
    ak820-stockctl simulate-rgb --color 66cabb
    pacman -Qk ak820-stock-studio
    # Exit GUI first:
    sudo pacman -R ak820-stock-studio

[Verification](docs/VERIFICATION.md) · [Licenses and attribution](NOTICE)

Combined application GPL-2.0-or-later. Original upstream MIT notices retained.
