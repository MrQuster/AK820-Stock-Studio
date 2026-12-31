# AK820 Stock Studio

Native GTK3 companion for Arch Linux / Hyprland and wired AJAZZ AK820 Pro stock firmware 1.14. Local music display, per-key lighting studio, profile editor and optional system-tray session. No replacement firmware or vendor Windows program.

[Русская версия документации](README.ru.md)

![Actual GTK display preview](evidence/ui/01-display.png)

## Install on Arch Linux x86_64

```sh
sh -c 'set -eu; f=$(mktemp); cleanup() { rm -f -- "$f"; }; trap cleanup EXIT; curl --proto "=https" --proto-redir "=https" -fsSL https://github.com/MrQuster/AK820-Stock-Studio/releases/download/v0.3.1/install-AK820.sh -o "$f"; printf "%s  %s\n" 6263782de041e2685f52c7424fe25143ad34bf37a578223716664511c2919db8 "$f" | sha256sum --check --strict; sh "$f"'
```

The script downloads the exact version and checks SHA-256 and package identity before asking pacman to install. You can inspect the downloaded script or compare its SHA-256 with the release notes first. Run as a normal user. Alternatively download the package, then:

    sudo pacman -U ./ak820-stock-studio-0.3.1-1-x86_64.pkg.tar.zst

Launch AK820 Studio from the application menu or run:

    ak820-stock-studio
    ak820-stock-studio --demo  # synthetic metadata, no device

## Features

- Display: smooth 128×128 **local** preview, MPRIS metadata/progress and local artwork, manually selected LRC lyrics, telemetry, photo/GIF import and export. Physical TFT streaming has not been established, so no automatic screen uploads.
- Lighting: theme colors from Matugen/Pywal, Hyprland window profiles, per-key drafts, animated color and audio-level previews. An optional experimental temporary RGB stream for the matching wired 1.14 revision requires passive identification and two explicit confirmations. It never saves settings to flash.
- Local profiles, Fn/key assignment drafts, knob plan and macro editor: no physical remapping or host input automation.
- Tray: closing the window hides it while the enabled sources run if tray support is available and enabled. Click its icon or launch the same app to restore. Exit stops the app and workers; master off stops synchronization and RGB without exiting. Without a tray, close exits instead. No automatic startup.
- No changes to device firmware/bootloader, receiver, Bluetooth, system-wide device permissions or input events. The optional narrowly scoped udev example is documentation only, not installed.

See [capabilities](docs/CAPABILITIES.md), [theme integration](docs/THEME.ru.md) and [protocol evidence](evidence/STOCK-EVIDENCE.md). Hardware was not connected for software testing. The standalone optional theme preview service is independent and never started or installed automatically.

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
