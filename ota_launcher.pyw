#!/usr/bin/env python3
"""Original Modern Dark-Theme Launcher & OTA Updater for Harvest Moon: BTN Mod M3.

Repo: ferryulfa-spec/HMBTN-EXE-OTA
- Pure Python stdlib + tkinter (zero extra dependencies).
- Safe hmbtn.ini editor (preserves unknown keys & M3-safe timing defaults).
- Per-component GitHub Releases OTA updater with SHA-256 verification.
- Never overwrites saves/ or hmbtn.ini.
"""
import hashlib, json, os, shutil, subprocess, sys, threading, urllib.request, zipfile
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

REPO = 'ferryulfa-spec/HMBTN-EXE-OTA'
MANIFEST_URL = f'https://raw.githubusercontent.com/{REPO}/main/manifest.json'
EXE_NAME = 'HarvestMoonBTN.exe'
INI_NAME = 'hmbtn.ini'
LOCAL_VER_FILE = 'ota_version.json'
PROTECTED_FILES = {'hmbtn.ini', 'ota_version.json'}
PROTECTED_DIRS = ('saves/', 'saves\\')

# Palette (modern dark slate + warm amber + emerald)
BG = '#12161c'
SIDEBAR = '#181d25'
CARD = '#1e242e'
BORDER = '#2d3543'
FG = '#e6eaf0'
MUTED = '#8c96a8'
AMBER = '#e6a23c'
GREEN = '#2ea043'
GREEN_HOVER = '#37b44e'
BTN_DARK = '#272f3c'

# M3-safe timing options (forced when saving to prevent vanilla address conflicts)
M3_SAFE_DEFAULTS = {
    'overclock': '100',
    'fastload': '0',
    'fastcard': '0',
    'quickui': '0',
    'skipscenes': '0',
}


def app_dir() -> str:
    if getattr(sys, 'frozen', False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def load_json(path: str) -> dict:
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def save_json(path: str, data: dict) -> None:
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2)
        f.write('\n')


def load_ini(path: str) -> tuple[dict, list[str]]:
    cfg = {}
    order = []
    if not os.path.isfile(path):
        return cfg, order
    with open(path, 'r', encoding='utf-8', errors='replace') as f:
        for line in f:
            raw = line.strip()
            if not raw or raw.startswith(('#', ';', '[')) or '=' not in raw:
                continue
            k, v = raw.split('=', 1)
            k, v = k.strip(), v.strip()
            if k not in cfg:
                order.append(k)
            cfg[k] = v
    return cfg, order


def save_ini(path: str, updates: dict) -> None:
    existing_lines = []
    seen = set()
    if os.path.isfile(path):
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            existing_lines = f.readlines()
    out = []
    for line in existing_lines:
        raw = line.strip()
        if raw and not raw.startswith(('#', ';', '[')) and '=' in raw:
            k = raw.split('=', 1)[0].strip()
            if k in updates:
                out.append(f'{k} = {updates[k]}\n')
                seen.add(k)
                continue
        out.append(line if line.endswith('\n') else line + '\n')
    for k, v in updates.items():
        if k not in seen:
            out.append(f'{k} = {v}\n')
    with open(path, 'w', encoding='utf-8') as f:
        f.writelines(out)


def fetch_manifest(timeout: int = 10) -> dict:
    req = urllib.request.Request(MANIFEST_URL, headers={'User-Agent': 'HMBTN-M3-Launcher'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8'))


def is_protected(rel_path: str) -> bool:
    norm = rel_path.replace('\\', '/').lstrip('./').lower()
    if norm in PROTECTED_FILES:
        return True
    return any(norm.startswith(d.replace('\\', '/')) for d in PROTECTED_DIRS)


def download_with_progress(url: str, dst: str, progress_cb) -> None:
    req = urllib.request.Request(url, headers={'User-Agent': 'HMBTN-M3-Launcher'})
    with urllib.request.urlopen(req, timeout=120) as r:
        total = int(r.headers.get('Content-Length') or 0)
        done = 0
        with open(dst, 'wb') as f:
            while True:
                buf = r.read(1 << 16)
                if not buf:
                    break
                f.write(buf)
                done += len(buf)
                if total > 0:
                    progress_cb(min(100.0, done * 100.0 / total), done, total)


def apply_component(base: str, name: str, comp: dict, progress_cb, status_cb) -> None:
    url = comp['url']
    want_sha = comp['sha256'].lower()
    target_rel = comp.get('target', '.')
    kind = comp.get('kind', 'zip')
    filename = comp.get('file') or os.path.basename(url)

    tmp_dir = os.path.join(base, '.ota_tmp')
    os.makedirs(tmp_dir, exist_ok=True)
    tmp_file = os.path.join(tmp_dir, filename)

    status_cb(f'Mengunduh {name} v{comp.get("version", "?")}...')
    progress_cb(0, 0, 0)
    download_with_progress(url, tmp_file, progress_cb)

    status_cb(f'Memverifikasi SHA-256 ({name})...')
    got_sha = sha256_file(tmp_file)
    if got_sha != want_sha:
        os.remove(tmp_file)
        raise ValueError(f'Checksum {name} tidak cocok!')

    dst_root = os.path.normpath(os.path.join(base, target_rel))
    os.makedirs(dst_root, exist_ok=True)

    status_cb(f'Memasang {name}...')
    if kind == 'zip':
        with zipfile.ZipFile(tmp_file, 'r') as z:
            for member in z.infolist():
                if member.is_dir() or is_protected(member.filename):
                    continue
                out_path = os.path.normpath(os.path.join(dst_root, member.filename))
                if not out_path.startswith(os.path.abspath(dst_root)):
                    continue
                os.makedirs(os.path.dirname(out_path), exist_ok=True)
                with z.open(member, 'r') as src, open(out_path, 'wb') as dst:
                    shutil.copyfileobj(src, dst)
        os.remove(tmp_file)
    else:
        if not is_protected(filename):
            shutil.move(tmp_file, os.path.join(dst_root, filename))
        elif os.path.exists(tmp_file):
            os.remove(tmp_file)

    shutil.rmtree(tmp_dir, ignore_errors=True)


def open_folder(path: str) -> None:
    os.makedirs(path, exist_ok=True)
    if sys.platform == 'win32':
        os.startfile(path)


class M3Launcher:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.base = app_dir()
        self.ini_path = os.path.join(self.base, INI_NAME)
        self.ver_path = os.path.join(self.base, LOCAL_VER_FILE)
        self.cfg, _ = load_ini(self.ini_path)
        self.manifest = None
        self.pending = {}
        self.active_tab = None

        root.title('Harvest Moon: BTN Mod M3 — Hub')
        root.geometry('760x500')
        root.minsize(720, 470)
        root.configure(bg=BG)

        self._init_vars()
        self._init_styles()
        self._build_layout()
        self.show_tab('home')

        threading.Thread(target=self.check_updates, daemon=True).start()

    def _init_vars(self):
        c = self.cfg
        self.v_renderer = tk.StringVar(value=c.get('renderer', 'vulkan'))
        self.v_upscale = tk.StringVar(value=c.get('upscale', '4'))
        ws = c.get('widescreen', '16:9')
        self.v_widescreen = tk.StringVar(value=ws if ws in ('16:9', '16:10', '21:9') else 'off')
        self.v_crt = tk.StringVar(value=c.get('crt', '0'))
        self.v_textspeed = tk.StringVar(value=c.get('textspeed', '1'))
        try:
            vol_init = max(0, min(100, int(c.get('volume', '100'))))
        except ValueError:
            vol_init = 100
        self.v_volume = tk.IntVar(value=vol_init)
        self.v_vsync = tk.BooleanVar(value=c.get('vsync', '1') != '0')
        self.v_fullscreen = tk.BooleanVar(value=c.get('fullscreen', '0') == '1')
        self.v_pgxp = tk.BooleanVar(value=c.get('pgxp', '1') != '0')
        self.v_perspective = tk.BooleanVar(value=c.get('perspective', '1') != '0')
        self.v_smoothshade = tk.BooleanVar(value=c.get('smoothshading', '1') != '0')
        self.v_depthtest = tk.BooleanVar(value=c.get('depthtest', '1') != '0')
        self.v_crackfix = tk.BooleanVar(value=c.get('crackfix', '1') != '0')

        self.v_texpack = tk.BooleanVar(value=c.get('texturepack', '1') != '0')
        self.v_texpack3d = tk.BooleanVar(value=c.get('texturepack3d', '1') != '0')
        self.v_portraits = tk.BooleanVar(value=c.get('portraits', '1') != '0')
        self.v_hdimages = tk.BooleanVar(value=c.get('hdimages', '1') != '0')
        self.v_smoothsprites = tk.BooleanVar(value=c.get('smoothsprites', '1') != '0')
        self.v_truecolor = tk.BooleanVar(value=c.get('truecolor', '1') != '0')
        self.v_dumptex = tk.BooleanVar(value=c.get('dumptextures', '0') == '1')
        self.v_dumptex3d = tk.BooleanVar(value=c.get('dumptextures3d', '0') == '1')

        self.v_card = tk.StringVar(value='1')
        self.v_host_addr = tk.StringVar(value='127.0.0.1:7777')
        self.v_status = tk.StringVar(value='Memeriksa pembaruan dari GitHub...')
        self.v_detail = tk.StringVar(value='')
        self.v_save_msg = tk.StringVar(value='')

    def _init_styles(self):
        style = ttk.Style()
        style.theme_use('clam')
        style.configure('TProgressbar', troughcolor=BG, background=AMBER, bordercolor=BORDER, lightcolor=AMBER, darkcolor=AMBER)

    def _build_layout(self):
        # Sidebar
        side = tk.Frame(self.root, bg=SIDEBAR, width=190, highlightbackground=BORDER, highlightthickness=1)
        side.pack(side='left', fill='y')
        side.pack_propagate(False)

        brand = tk.Frame(side, bg=SIDEBAR, padx=16, pady=18)
        brand.pack(fill='x')
        tk.Label(brand, text='HMBTN M3', bg=SIDEBAR, fg=AMBER, font=('Segoe UI', 14, 'bold')).pack(anchor='w')
        tk.Label(brand, text='Mod By Ferry', bg=SIDEBAR, fg=MUTED, font=('Segoe UI', 8)).pack(anchor='w', pady=(2, 0))

        self.nav_btns = {}
        for key, label in [
            ('home', 'Beranda & Update'),
            ('graphics', 'Grafis & Layar'),
            ('textures', 'Tekstur & Aset HD'),
            ('coop', 'Co-op & Save'),
        ]:
            b = tk.Button(
                side, text=label, anchor='w', padx=18, pady=11,
                bg=SIDEBAR, fg=FG, activeforeground='#fff', activebackground=CARD,
                bd=0, relief='flat', cursor='hand2', font=('Segoe UI', 10),
                command=lambda k=key: self.show_tab(k),
            )
            b.pack(fill='x', padx=8, pady=2)
            self.nav_btns[key] = b

        # Bottom sidebar quick status
        tk.Label(side, textvariable=self.v_save_msg, bg=SIDEBAR, fg=GREEN, font=('Segoe UI', 8), wraplength=160).pack(
            side='bottom', anchor='w', padx=16, pady=12
        )

        # Main area
        right = tk.Frame(self.root, bg=BG)
        right.pack(side='left', fill='both', expand=True)

        self.content = tk.Frame(right, bg=BG, padx=22, pady=18)
        self.content.pack(fill='both', expand=True)

        # Bottom action bar
        bar = tk.Frame(right, bg=SIDEBAR, padx=20, pady=12, highlightbackground=BORDER, highlightthickness=1)
        bar.pack(fill='x', side='bottom')

        self.btn_save = tk.Button(
            bar, text='Simpan Pengaturan', bg=BTN_DARK, fg=FG, activebackground='#343e4f',
            activeforeground='#fff', bd=0, padx=14, pady=8, cursor='hand2', font=('Segoe UI', 9, 'bold'),
            command=self.save_settings,
        )
        self.btn_save.pack(side='left')

        self.btn_update = tk.Button(
            bar, text='Update OTA', bg=AMBER, fg='#141414', activebackground='#f0b14d',
            bd=0, padx=14, pady=8, cursor='hand2', font=('Segoe UI', 9, 'bold'),
            state='disabled', command=self.start_update,
        )
        self.btn_update.pack(side='right', padx=(8, 0))

        self.btn_play = tk.Button(
            bar, text='▶  Mainkan Game', bg=GREEN, fg='#fff', activebackground=GREEN_HOVER,
            activeforeground='#fff', bd=0, padx=20, pady=8, cursor='hand2', font=('Segoe UI', 10, 'bold'),
            command=lambda: self.launch_game([]),
        )
        self.btn_play.pack(side='right')

        # Build pages
        self.pages = {
            'home': self._make_home_page(),
            'graphics': self._make_graphics_page(),
            'textures': self._make_textures_page(),
            'coop': self._make_coop_page(),
        }

    def _card(self, parent, title: str):
        box = tk.Frame(parent, bg=CARD, padx=16, pady=12, highlightbackground=BORDER, highlightthickness=1)
        box.pack(fill='x', pady=(0, 12))
        tk.Label(box, text=title, bg=CARD, fg=AMBER, font=('Segoe UI', 9, 'bold')).pack(anchor='w', pady=(0, 6))
        return box

    def _chk(self, parent, text: str, var: tk.BooleanVar):
        cb = tk.Checkbutton(
            parent, text=text, variable=var, bg=CARD, fg=FG, selectcolor=BG,
            activebackground=CARD, activeforeground='#fff', font=('Segoe UI', 9), bd=0, cursor='hand2'
        )
        cb.pack(anchor='w', pady=2)
        return cb

    def _make_home_page(self):
        p = tk.Frame(self.content, bg=BG)
        tk.Label(p, text='Beranda & Pembaruan OTA', bg=BG, fg=FG, font=('Segoe UI', 14, 'bold')).pack(anchor='w', pady=(0, 12))

        c1 = self._card(p, 'STATUS PEMBARUAN')
        tk.Label(c1, textvariable=self.v_status, bg=CARD, fg=FG, font=('Segoe UI', 9), wraplength=480, justify='left').pack(anchor='w')
        self.progress = ttk.Progressbar(c1, mode='determinate', maximum=100)
        self.progress.pack(fill='x', pady=(10, 4))
        tk.Label(c1, textvariable=self.v_detail, bg=CARD, fg=MUTED, font=('Segoe UI', 8)).pack(anchor='w')

        c2 = self._card(p, 'KOMPONEN TERPASANG')
        self.comp_box = tk.Frame(c2, bg=CARD)
        self.comp_box.pack(fill='x')
        self._refresh_comp_list()
        return p

    def _refresh_comp_list(self):
        for w in self.comp_box.winfo_children():
            w.destroy()
        local = load_json(self.ver_path)
        remote_comps = (self.manifest or {}).get('components', {})
        keys = sorted(set(local.keys()) | set(remote_comps.keys())) or ['exe', 'data', 'portraits']
        for k in keys:
            row = tk.Frame(self.comp_box, bg=CARD)
            row.pack(fill='x', pady=2)
            lv = local.get(k, '-')
            rv = remote_comps.get(k, {}).get('version', '-')
            state_col = GREEN if (rv != '-' and lv == rv) else (AMBER if rv != '-' else MUTED)
            tk.Label(row, text=k.upper(), bg=CARD, fg=FG, width=12, anchor='w', font=('Segoe UI', 9, 'bold')).pack(side='left')
            tk.Label(row, text=f'Lokal: {lv}', bg=CARD, fg=MUTED, width=14, anchor='w', font=('Segoe UI', 9)).pack(side='left')
            tk.Label(row, text=f'Terbaru: {rv}', bg=CARD, fg=state_col, font=('Segoe UI', 9)).pack(side='left')

    def _make_graphics_page(self):
        p = tk.Frame(self.content, bg=BG)
        tk.Label(p, text='Grafis & Layar', bg=BG, fg=FG, font=('Segoe UI', 14, 'bold')).pack(anchor='w', pady=(0, 12))

        c1 = self._card(p, 'RENDERER & RESOLUSI')
        g = tk.Frame(c1, bg=CARD)
        g.pack(fill='x')

        tk.Label(g, text='Renderer', bg=CARD, fg=FG, font=('Segoe UI', 9)).grid(row=0, column=0, sticky='w', pady=4)
        ttk.Combobox(g, textvariable=self.v_renderer, values=['vulkan', 'software'], state='readonly', width=14).grid(row=0, column=1, sticky='w', padx=12)

        tk.Label(g, text='Upscale', bg=CARD, fg=FG, font=('Segoe UI', 9)).grid(row=1, column=0, sticky='w', pady=4)
        ttk.Combobox(g, textvariable=self.v_upscale, values=['1', '2', '3', '4', '6', '8'], state='readonly', width=14).grid(row=1, column=1, sticky='w', padx=12)

        tk.Label(g, text='Widescreen', bg=CARD, fg=FG, font=('Segoe UI', 9)).grid(row=2, column=0, sticky='w', pady=4)
        ttk.Combobox(g, textvariable=self.v_widescreen, values=['off', '16:9', '16:10', '21:9'], state='readonly', width=14).grid(row=2, column=1, sticky='w', padx=12)

        tk.Label(g, text='CRT Filter (0=Off, 1=Scanlines, 2=CRT)', bg=CARD, fg=FG, font=('Segoe UI', 9)).grid(row=3, column=0, sticky='w', pady=4)
        ttk.Combobox(g, textvariable=self.v_crt, values=['0', '1', '2'], state='readonly', width=14).grid(row=3, column=1, sticky='w', padx=12)

        tk.Label(g, text='Kecepatan Dialog (1=Asli, 3=Cepat, 8=Instan)', bg=CARD, fg=FG, font=('Segoe UI', 9)).grid(row=4, column=0, sticky='w', pady=4)
        ttk.Combobox(g, textvariable=self.v_textspeed, values=['1', '2', '3', '8'], state='readonly', width=14).grid(row=4, column=1, sticky='w', padx=12)

        tk.Label(g, text='Volume Master (%)', bg=CARD, fg=FG, font=('Segoe UI', 9)).grid(row=5, column=0, sticky='w', pady=4)
        tk.Scale(
            g, from_=0, to=100, orient='horizontal', variable=self.v_volume,
            bg=CARD, fg=FG, troughcolor=BG, highlightthickness=0, bd=0, length=150,
            activebackground=AMBER, sliderrelief='flat'
        ).grid(row=5, column=1, sticky='w', padx=12)

        c2 = self._card(p, 'PENINGKATAN 3D & TAMPILAN')
        self._chk(c2, 'VSync (disarankan aktif)', self.v_vsync)
        self._chk(c2, 'Mulai dalam mode Fullscreen (F11 / Alt+Enter di game)', self.v_fullscreen)
        self._chk(c2, 'PGXP (mengurangi polygon goyang khas PS1)', self.v_pgxp)
        self._chk(c2, 'Koreksi Perspektif Tekstur', self.v_perspective)
        self._chk(c2, 'Smooth Shading & Depth Test', self.v_smoothshade)
        self._chk(c2, 'Crack Fix (celah antar polygon)', self.v_crackfix)
        return p

    def _make_textures_page(self):
        p = tk.Frame(self.content, bg=BG)
        tk.Label(p, text='Tekstur & Aset HD', bg=BG, fg=FG, font=('Segoe UI', 14, 'bold')).pack(anchor='w', pady=(0, 12))

        c1 = self._card(p, 'PAKET TEKSTUR HD (BEBAS VRAM PS1)')
        self._chk(c1, 'Texture Pack 2D (textures/)', self.v_texpack)
        self._chk(c1, 'Texture Pack 3D (textures/3d/)', self.v_texpack3d)
        self._chk(c1, 'HD Portraits & Title Logo (textures/portraits/)', self.v_portraits)
        self._chk(c1, 'HD Images / UI', self.v_hdimages)
        self._chk(c1, 'Smooth Sprites & True Color', self.v_smoothsprites)

        c2 = self._card(p, 'ALAT DUMP TEKSTUR (UNTUK MODDER)')
        self._chk(c2, 'Dump Tekstur 2D ke textures/dump/', self.v_dumptex)
        self._chk(c2, 'Dump Tekstur 3D ke textures/dump/3d/', self.v_dumptex3d)
        tk.Label(c2, text='Tips: Di dalam game tekan Ctrl+R untuk reload tekstur, Ctrl+T untuk toggle.', bg=CARD, fg=MUTED, font=('Segoe UI', 8)).pack(anchor='w', pady=(6, 0))

        row = tk.Frame(p, bg=BG)
        row.pack(fill='x', pady=(4, 0))
        tk.Button(row, text='Buka Folder textures\\', bg=BTN_DARK, fg=FG, bd=0, padx=12, pady=7, cursor='hand2',
                  command=lambda: open_folder(os.path.join(self.base, 'textures'))).pack(side='left', padx=(0, 8))
        tk.Button(row, text='Buka Folder textures\\portraits\\', bg=BTN_DARK, fg=FG, bd=0, padx=12, pady=7, cursor='hand2',
                  command=lambda: open_folder(os.path.join(self.base, 'textures', 'portraits'))).pack(side='left')
        return p

    def _make_coop_page(self):
        p = tk.Frame(self.content, bg=BG)
        tk.Label(p, text='Co-op & Memory Card', bg=BG, fg=FG, font=('Segoe UI', 14, 'bold')).pack(anchor='w', pady=(0, 12))

        c1 = self._card(p, 'MEMORY CARD (SLOT 1)')
        row = tk.Frame(c1, bg=CARD)
        row.pack(fill='x')
        tk.Label(row, text='Pilih Bank Kartu', bg=CARD, fg=FG, font=('Segoe UI', 9)).pack(side='left')
        ttk.Combobox(row, textvariable=self.v_card, values=['1', '2', '3', '4'], state='readonly', width=6).pack(side='left', padx=10)
        tk.Button(row, text='Main dengan Bank Ini', bg=BTN_DARK, fg=FG, bd=0, padx=10, pady=5, cursor='hand2',
                  command=lambda: self.launch_game(['--card', self.v_card.get()])).pack(side='left', padx=6)
        tk.Button(row, text='Buka Folder saves\\', bg=BTN_DARK, fg=FG, bd=0, padx=10, pady=5, cursor='hand2',
                  command=lambda: open_folder(os.path.join(self.base, 'saves'))).pack(side='left')
        row_imp = tk.Frame(c1, bg=CARD)
        row_imp.pack(fill='x', pady=(8, 0))
        tk.Button(row_imp, text='Impor Memory Card (.mcd / .mcr / .srm)...', bg=AMBER, fg='#141414',
                  activebackground='#f0b14d', bd=0, padx=12, pady=6, cursor='hand2', font=('Segoe UI', 9, 'bold'),
                  command=self.import_memcard).pack(side='left')

        c2 = self._card(p, 'CO-OP 2 PEMAIN (EKSPERIMENTAL DI M3)')
        tk.Label(c2, text='Catatan: p2 memakai hook alamat vanilla; jika terjadi crash di M3, mainkan mode 1P.', bg=CARD, fg=MUTED, font=('Segoe UI', 8)).pack(anchor='w', pady=(0, 6))
        r1 = tk.Frame(c2, bg=CARD)
        r1.pack(fill='x', pady=3)
        tk.Button(r1, text='Local Co-op (--p2)', bg=BTN_DARK, fg=FG, bd=0, padx=12, pady=6, cursor='hand2',
                  command=lambda: self.launch_game(['--p2'])).pack(side='left', padx=(0, 8))
        tk.Button(r1, text='Local Co-op Dual View', bg=BTN_DARK, fg=FG, bd=0, padx=12, pady=6, cursor='hand2',
                  command=lambda: self.launch_game(['--p2', '--p2view', '1'])).pack(side='left')

        r2 = tk.Frame(c2, bg=CARD)
        r2.pack(fill='x', pady=(8, 0))
        tk.Button(r2, text='Online Host', bg=BTN_DARK, fg=FG, bd=0, padx=12, pady=6, cursor='hand2',
                  command=lambda: self.launch_game(['--host'])).pack(side='left', padx=(0, 8))
        tk.Entry(r2, textvariable=self.v_host_addr, bg=BG, fg=FG, insertbackground=FG, bd=0, width=22, font=('Segoe UI', 9)).pack(side='left', padx=(0, 8), ipady=5)
        tk.Button(r2, text='Online Join', bg=BTN_DARK, fg=FG, bd=0, padx=12, pady=6, cursor='hand2',
                  command=lambda: self.launch_game(['--join', self.v_host_addr.get().strip()])).pack(side='left')
        return p

    def show_tab(self, key: str):
        for k, page in self.pages.items():
            page.pack_forget()
            self.nav_btns[k].configure(bg=SIDEBAR, fg=FG)
        self.pages[key].pack(fill='both', expand=True)
        self.nav_btns[key].configure(bg=CARD, fg=AMBER)
        self.active_tab = key

    def collect_ini(self) -> dict:
        ws = self.v_widescreen.get()
        updates = {
            'renderer': self.v_renderer.get(),
            'upscale': self.v_upscale.get(),
            'widescreen': ws,
            'aspect43': '1' if ws == 'off' else '0',
            'crt': self.v_crt.get(),
            'textspeed': self.v_textspeed.get(),
            'volume': str(self.v_volume.get()),
            'vsync': '1' if self.v_vsync.get() else '0',
            'fullscreen': '1' if self.v_fullscreen.get() else '0',
            'pgxp': '1' if self.v_pgxp.get() else '0',
            'perspective': '1' if self.v_perspective.get() else '0',
            'smoothshading': '1' if self.v_smoothshade.get() else '0',
            'depthtest': '1' if self.v_smoothshade.get() else '0',
            'crackfix': '1' if self.v_crackfix.get() else '0',
            'texturepack': '1' if self.v_texpack.get() else '0',
            'texturepack3d': '1' if self.v_texpack3d.get() else '0',
            'portraits': '1' if self.v_portraits.get() else '0',
            'hdimages': '1' if self.v_hdimages.get() else '0',
            'smoothsprites': '1' if self.v_smoothsprites.get() else '0',
            'truecolor': '1' if self.v_smoothsprites.get() else '0',
            'dumptextures': '1' if self.v_dumptex.get() else '0',
            'dumptextures3d': '1' if self.v_dumptex3d.get() else '0',
        }
        updates.update(M3_SAFE_DEFAULTS)
        return updates

    def save_settings(self):
        save_ini(self.ini_path, self.collect_ini())
        self.v_save_msg.set('Pengaturan tersimpan ✓')
        self.root.after(2500, lambda: self.v_save_msg.set(''))

    def import_memcard(self):
        path = filedialog.askopenfilename(
            title='Pilih File Memory Card PS1 (128 KB)',
            filetypes=[
                ('PS1 Memory Card', '*.mcd *.mcr *.srm *.sav'),
                ('Semua File', '*.*'),
            ],
        )
        if not path:
            return
        try:
            with open(path, 'rb') as f:
                data = f.read()
        except Exception as e:
            messagebox.showerror('Impor Gagal', f'Tidak bisa membaca file:\n{e}')
            return

        if len(data) != 0x20000 or data[:2] != b'MC':
            messagebox.showerror(
                'Format Tidak Valid',
                f'File harus berupa raw PS1 memory card 128 KB (131.072 byte) dengan header "MC".\n\n'
                f'Ukuran terbaca: {len(data):,} byte\nHeader: {data[:2]!r}',
            )
            return

        found = []
        for slot in range(1, 16):
            ent = data[slot * 128:(slot + 1) * 128]
            if ent[0] == 0x51:
                nm = ent[10:30].split(b'\x00', 1)[0].decode('ascii', 'replace')
                if nm:
                    found.append(nm)

        bank = self.v_card.get()
        saves_dir = os.path.join(self.base, 'saves')
        os.makedirs(saves_dir, exist_ok=True)
        dst_name = 'card1.mcd' if bank == '1' else f'card1_{bank}.mcd'
        dst_path = os.path.join(saves_dir, dst_name)

        summary = '\n'.join(f'• {n}' for n in found) if found else '(Kartu kosong / belum ada file save)'
        if not messagebox.askyesno(
            'Konfirmasi Impor Memory Card',
            f'Impor ke Bank {bank} ({dst_name})?\n\n'
            f'Save terdeteksi:\n{summary}\n\n'
            f'(File {dst_name} lama akan dibackup otomatis ke {dst_name}.bak)',
        ):
            return

        if os.path.isfile(dst_path):
            shutil.copy2(dst_path, dst_path + '.bak')
        with open(dst_path, 'wb') as f:
            f.write(data)
        with open(os.path.join(saves_dir, 'card_bank.txt'), 'w', encoding='ascii') as f:
            f.write(f'{bank}\n')

        self.v_save_msg.set(f'Impor Bank {bank} selesai ✓')
        self.root.after(3000, lambda: self.v_save_msg.set(''))
        messagebox.showinfo('Impor Berhasil', f'Memory card berhasil diimpor ke Bank {bank} ({dst_name}).\nGame akan langsung memuat kartu ini saat dibuka.')

    def launch_game(self, extra_args: list[str]):
        exe = os.path.join(self.base, EXE_NAME)
        if not os.path.isfile(exe):
            messagebox.showerror('HMBTN M3', f'{EXE_NAME} belum ada di:\n{self.base}\n\nKlik Update OTA dulu untuk mengunduh.')
            return
        self.save_settings()
        subprocess.Popen([exe, *extra_args], cwd=self.base)
        self.root.destroy()

    def set_status(self, msg: str):
        self.root.after(0, lambda: self.v_status.set(msg))

    def set_progress(self, pct: float, done: int, total: int):
        def _apply():
            self.progress['value'] = pct
            if total > 0:
                self.v_detail.set(f'{done / (1024 * 1024):.1f} / {total / (1024 * 1024):.1f} MB ({pct:.0f}%)')
            else:
                self.v_detail.set('')
        self.root.after(0, _apply)

    def check_updates(self):
        local = load_json(self.ver_path)
        try:
            self.manifest = fetch_manifest()
        except Exception as e:
            self.set_status(f'Mode offline / gagal terhubung ke GitHub ({e}).')
            self.root.after(0, self._refresh_comp_list)
            return

        comps = self.manifest.get('components', {})
        pending = {
            name: comp for name, comp in comps.items()
            if comp.get('url') and comp.get('sha256') and local.get(name) != comp.get('version')
        }
        self.pending = pending
        self.root.after(0, self._refresh_comp_list)
        ver = self.manifest.get('version', '?')
        notes = self.manifest.get('notes', '')
        if pending:
            msg = f'Update v{ver} tersedia: {", ".join(pending.keys())}'
            if notes:
                msg += f'\n{notes}'
            self.set_status(msg)
            self.root.after(0, lambda: self.btn_update.configure(state='normal'))
        else:
            self.set_status(f'Semua komponen sudah versi terbaru (v{ver}).')

    def start_update(self):
        self.btn_update.configure(state='disabled')
        self.btn_play.configure(state='disabled')
        self.show_tab('home')
        threading.Thread(target=self._run_update, daemon=True).start()

    def _run_update(self):
        local = load_json(self.ver_path)
        try:
            for name, comp in self.pending.items():
                apply_component(self.base, name, comp, self.set_progress, self.set_status)
                local[name] = comp.get('version')
                save_json(self.ver_path, local)
                self.root.after(0, self._refresh_comp_list)
            self.set_progress(100, 0, 0)
            self.set_status('Semua pembaruan selesai! Siap dimainkan.')
            self.root.after(0, lambda: self.btn_play.configure(state='normal'))
        except Exception as e:
            self.set_status(f'Update gagal: {e}')
            self.root.after(0, lambda: self.btn_update.configure(state='normal'))
            self.root.after(0, lambda: self.btn_play.configure(state='normal'))


def main():
    root = tk.Tk()
    M3Launcher(root)
    root.mainloop()


if __name__ == '__main__':
    main()
