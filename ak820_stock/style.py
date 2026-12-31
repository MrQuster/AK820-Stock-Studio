"""Native GTK3 styles. No network assets or external fonts."""
CSS='''
window, dialog, popover, .background {background-color:#15181e;color:#f6f2ee;font-family:Cantarell,"DejaVu Sans",sans-serif;font-size:14px;}
label {color:#f4f1ec;} .sidebar {background:#1a1d23;border-right:1px solid #32363e;padding:22px 14px 17px;}
.body {padding:23px 27px 14px;} .brand {font-size:21px;font-weight:800;letter-spacing:-.6px;}
.logo {background:#ff946f;border-radius:9px;color:#291a14;font-weight:900;font-size:16px;padding:9px 6px;}
.eyebrow {color:#ffad91;font-size:11px;letter-spacing:1.4px;font-weight:700;} .eyebrow-muted {color:#9da8b6;font-size:11px;letter-spacing:1px;font-weight:700;}
.title {font-size:33px;font-weight:800;letter-spacing:-1.4px;} .section {font-size:17px;font-weight:700;letter-spacing:-.3px;}
.lead {font-size:14px;color:#b7bdc8;} .muted {font-size:13px;color:#adb5c2;} .micro {font-size:12px;color:#acb4c2;}
.tag {font-size:11px;font-weight:700;color:#ffd1bb;background:#3b2a25;padding:5px 9px;border-radius:6px;}
.safety {font-size:12px;color:#9bd7c3;} .accent {color:#ffab8a;} .mono {font-family:monospace;font-size:12px;color:#c9d1dc;}
.panel,.panel-soft {background:#1c2027;border:1px solid #333943;border-radius:13px;padding:15px;}
.panel-soft {background:#191d24;} .well {background:#101318;border:1px solid #363b44;border-radius:15px;padding:14px;}
.lens {background:#101013;border:3px solid #272a32;border-radius:8px;padding:4px;}
.rule {background:#343943;min-height:1px;border:0;}
button,entry,combobox button,spinbutton {color:#f0ede9;background:#292e37;border:1px solid #404650;border-radius:7px;padding:6px 10px;box-shadow:none;text-shadow:none;min-height:20px;}
progressbar trough {background:#343943;border:1px solid #414650;border-radius:6px;min-height:7px;} progressbar progress {background:#ff9d79;border:0;border-radius:5px;min-height:7px;}
entry selection {background:#83543e;color:white;} button:hover {background:#353b46;border-color:#555c68;} button:active {background:#41414b;}
button:focus,entry:focus,switch:focus {outline:2px solid #ffbd9f;outline-offset:-2px;} button:disabled {background:#24272d;color:#8b929d;border-color:#393d45;}
button.nav {background:transparent;border:1px solid transparent;padding:10px 9px;} button.nav label,button.nav image {color:#c1c6ce;font-weight:600;}
button.nav:hover {background:#252a33;} button.nav.sel {background:#382a26;border-color:#584035;} button.nav.sel label,button.nav.sel image {color:#ffb694;}
button.cta {color:#211711;background:#ffa581;border-color:#ffa581;font-weight:700;} button.cta label {color:#211711;font-weight:700;} button.cta:hover {background:#ffbd9f;} button.cta:disabled {background:#30343b;border-color:#444953;} button.cta:disabled label {color:#a5acb6;} progressbar text {color:#cfd6de;font-weight:600;}
button.chip {padding:4px 10px;min-height:18px;} button.chip.sel {background:#45312a;border-color:#ae735c;} button.chip.sel label {color:#ffd0b6;}
switch {background:#343943;border:1px solid #555b64;border-radius:12px;min-width:36px;min-height:19px;} switch:checked{background:#b56848;border-color:#cd8666;} switch slider {background:#ecebe8;border:none;border-radius:10px;min-width:17px;min-height:17px;margin:1px;}
button.studio-toggle,button.studio-toggle:hover,button.studio-toggle:checked {min-height:20px;min-width:40px;padding:0;border:0;background:transparent;box-shadow:none;}
button.mod-key {padding:4px 8px;min-height:16px;} button.mod-key:checked {background:#583b30;border-color:#c37a55;} button.mod-key:checked label {color:#ffceaf;}
button.key {min-width:0;min-height:0;padding:0;border-width:1px;border-bottom-width:3px;border-radius:5px;background:#2b3038;} button.key label {font-family:monospace;font-size:10px;color:#e4e5e9;}
button.key.sel {border-top-color:#ffe7d8;border-left-color:#ffe7d8;border-right-color:#ffe7d8;background:#554238;} button.key:hover {background:#444953;}
button.dial {background:#373a40;border:2px solid #9b9ca4;border-radius:30px;padding:0;min-width:0;min-height:0;} button.dial label {font-size:16px;color:#f9b193;}
.statusline {border-top:1px solid #333840;padding-top:9px;} .pill {color:#bac8d2;font-size:12px;} scrolledwindow,viewport,list {background:transparent;border:none;} .macrostep {font-family:monospace;color:#e0e4ea;}
checkbutton check {background:#343943;border:1px solid #59606d;} checkbutton check:checked {background:#bd7756;}
menu,menuitem,popover contents {background:#282c34;color:#fff;} menuitem:hover {background:#424650;}
'''
