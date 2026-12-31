# 0.3.4: choosing real files on Arch

The imported pixels and the file chooser are tested independently: select a real local image/GIF, cancel without replacing an existing preview, and verify explicit acceptance before an overwrite. On deployments that cannot decode the Studio SVG probe, the application bypasses only its own native icon/thumbnail dialogs, not the system security policy. The hardware endpoint remains mocked; no USB or firmware writes in these tests.

# 0.3.3 acceptance and boundaries

On an isolated Arch x86_64 installation with signed runtime dependencies: package upgrade using the previous release helper, exact installed version and package file check, GTK tabs, MPRIS now playing over a real private session bus, tray close/restore/quit, update confirmation and restart; normal OS authentication UI is simulated. New manual media flow is exercised under GTK: user-confirmed destination and imported GIF, stop/await RGB, progress, disconnect/replug, cancel and no automatic writes. 137 unit tests plus five installed-package contract checks. No physical device, firmware write, native Wayland/Hyprland session or live framebuffer validation. See [protocol evidence](../evidence/MEDIA-1.14.md) and [mock transfer screenshot](../evidence/ui/13-gif-uploading.png).

---

# Release QA · AK820 Stock Studio 0.3.2-1

**Test environment.** Isolated official Arch Linux x86_64 bootstrap dated 2026-12-01, archive verified against Arch’s published SHA-256. Dependencies installed by pacman from official Arch repositories. Pacman 7.1.0/libalpm 16, Python 3.14.10, GTK 3.24.52, Pillow 13.0, system-provided virtual X11 display. No keyboard, receiver, audio monitor, physical GPIO or firmware update tool was made available. No tests made real USB writes.

**Installed, not only imported from a checkout.** The native pacman package was installed in the isolated Arch root, and its public GUI was opened as an ordinary test user. No dependency checks were bypassed. Six complete pages were visited and rendered, plus idle, telemetry and imported-media states; see `evidence/ui`. One optional system-theme icon emitted a warning in the restricted nested container; no page failed. No shared device permissions, daemon or login autostart were installed. The optional udev example is documentation only; `udevadm verify` passed its syntax, not real hardware/access-control behaviour.

* 95 core unit/contract tests: 38 MPRIS/music/lyrics/GIF cases, 12 host-theme tests, 25 passive backend and mock protocol tests, 13 transient-RGB transport tests, and 7 editor tests.
* 5 further checks against the installed package cover desktop and command entry points, shipping disabled by default, documentation, optional-only permissions/service examples and no firmware image. No physical device needed for any of these.
* GUI workflow, separate from unit counts: cold start defaults off; six pages; 81-key physical preview; recording and saving local macro drafts; two distinct simulated RGB consents; cancellation; off stops new mock sends; re-enable does not automatically resume. All shortcuts used the installed code. Linux's kernel may finish a previously issued USB transfer after cancellation; the app does not intentionally start another.
* Real local D-Bus fixture (cookie-authenticated loopback in a disposable environment) reported no player, then a named MPRIS player returning Unicode title, multiple artists, duration, position and local artwork URI. No music/lyrics were downloaded. Hyprland integration, output levels and available hardware sensors are tested with fixtures, not claimed to be validated in a real user's session.
* Menu entry syntax `desktop-file-validate` and optional rule syntax `udevadm verify` succeeded. The RGB test is for the specified 1.14 wired revision only, guarded by passive checks and separate manual confirmation. The physical screen transport is disabled.

**Recheck locally from extracted sources:**

```sh
PYTHONPATH=. python -m unittest discover -s tests
python tests/installed_contract.py          # after pacman install
ak820-stock-studio --demo                    # launches native app in desktop
PYTHONPATH=. dbus-run-session -- python tests/mpris_fixture.py
```

`packaging/build-release.py --output dist` builds the offline normalized release from these exact sources (bsdtar + zstd required). `PKGBUILD` provides the regular Arch makepkg workflow. The matching package SHA-256 is pinned into the adjacent optional local installer. The release script targets the tagged project release; a publishing step uploads those exact artifacts.

## Tray release verification

The installed 0.3.1 package was tested again in official Arch. A real private D-Bus bus and an isolated test StatusNotifierWatcher were used to exercise SNI registration and four icon pixmap sizes, DBusMenu layout and actions, window close-to-hide/activate/re-hide, host loss, watcher loss, tray opt-out and full Exit. A running mock RGB worker observed cancellation, completed cleanup, and was joined before exit. All earlier 95+5 automatic tests and the real synthetic MPRIS workflow were repeated. No physical hardware was accessed.

The installer test exercises success, modified archive, invalid package identity, network failure, declined install, incompatible OS, architecture, and root user. No real sudo is invoked by this fixture. The generated script pins a tagged release and a specific package SHA-256; test fixtures simulate the download. Actual public asset download is verified at publication time.

Recheck the tray protocol test on a private test D-Bus session with an available graphical display:
    PYTHONPATH=. AK820_TRAY_TEST_BUS=private dbus-run-session -- python tests/tray_ui.py

## Update release 0.3.2

The root helper passed 15 adversarial tests covering repository identity, stable upgrade-only versions, exact asset origin/name/size/state, manifest and download SHA-256, duplicate metadata fields, redirects, package architecture, rejected CLI and the non-passwordless polkit policy. Seven unprivileged UI update checks also passed.

A signed-dependency official Arch root first installed 0.3.1, then the actual updater helper was run with an offline mock HTTPS response for the final 0.3.2 package. Its production package verification and real pacman -U transaction successfully updated the installed package; retrying the same version was refused. The graphical polkit agent itself is not available in the container; cancellation/error are tested through mocked child statuses. The GTK test covers checking, active synchronization confirmation, requesting and waiting for RGB cancellation before launching the helper, no exit/re-enable during the transaction, status, success and app-only restart, and failed auth. No physical device was attached. Package manager signature policy is not bypassed by the shipped helper.
