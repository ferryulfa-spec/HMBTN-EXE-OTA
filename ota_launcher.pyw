#!/usr/bin/env python3
"""OTA Launcher & Updater for HMBTN-ReFarmed M3 (ferryulfa-spec/HMBTN-EXE-OTA).

- Checks manifest.json from GitHub raw URL (stdlib only, no extra pip packages).
- Downloads ONLY components whose version differs from local ota_version.json.
- Verifies SHA-256 before extracting/applying.
- NEVER overwrites saves/ or hmbtn.ini.
- Falls back gracefully to launching HarvestMoonBTN.exe when offline.
"""
import hashlib, io, json, os, shutil, subprocess, sys, threading, urllib.request, zipfile
import tkinter as tk
from tkinter import messagebox, ttk

REPO = 'ferryulfa-spec/HMBTN-EXE-OTA'
MANIFEST_URL = f'https://raw.githubusercontent.com/{REPO}/main/manifest.json'
EXE_NAME = 'HarvestMoonBTN.exe'
LOCAL_VER_FILE = 'ota_version.json'
PROTECTED_FILES = {'hmbtn.ini', 'ota_version.json'}
PROTECTED_DIRS = ('saves/', 'saves\\')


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


def load_local_versions(base: str) -> dict:
    p = os.path.join(base, LOCAL_VER_FILE)
    if not os.path.isfile(p):
        return {}
    try:
        with open(p, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def save_local_versions(base: str, data: dict) -> None:
    p = os.path.join(base, LOCAL_VER_FILE)
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2)
        f.write('\n')


def fetch_manifest(timeout: int = 10) -> dict:
    req = urllib.request.Request(MANIFEST_URL, headers={'User-Agent': 'HMBTN-M3-OTA-Launcher'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8'))


def is_protected(rel_path: str) -> bool:
    norm = rel_path.replace('\\', '/').lstrip('./')
    low = norm.lower()
    if low in PROTECTED_FILES:
        return True
    return any(low.startswith(d.replace('\\', '/')) for d in PROTECTED_DIRS)


def download_with_progress(url: str, dst: str, progress_cb) -> None:
    req = urllib.request.Request(url, headers={'User-Agent': 'HMBTN-M3-OTA-Launcher'})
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
    kind = comp.get('kind', 'zip')  # 'zip' or 'file'
    filename = comp.get('file') or os.path.basename(url)

    tmp_dir = os.path.join(base, '.ota_tmp')
    os.makedirs(tmp_dir, exist_ok=True)
    tmp_file = os.path.join(tmp_dir, filename)

    status_cb(f'Mengunduh {name} ({comp.get("version", "")})...')
    progress_cb(0, 0, 0)
    download_with_progress(url, tmp_file, progress_cb)

    status_cb(f'Memverifikasi SHA-256 {name}...')
    got_sha = sha256_file(tmp_file)
    if got_sha != want_sha:
        os.remove(tmp_file)
        raise ValueError(f'Checksum tidak cocok untuk {name} (diharapkan {want_sha[:12]}..., dapat {got_sha[:12]}...)')

    dst_root = os.path.normpath(os.path.join(base, target_rel))
    os.makedirs(dst_root, exist_ok=True)

    status_cb(f'Memasang {name}...')
    if kind == 'zip':
        with zipfile.ZipFile(tmp_file, 'r') as z:
            for member in z.infolist():
                if member.is_dir():
                    continue
                if is_protected(member.filename):
                    continue
                out_path = os.path.normpath(os.path.join(dst_root, member.filename))
                if not out_path.startswith(os.path.abspath(dst_root)):
                    continue
                os.makedirs(os.path.dirname(out_path), exist_ok=True)
                with z.open(member, 'r') as src, open(out_path, 'wb') as dst:
                    shutil.copyfileobj(src, dst)
        os.remove(tmp_file)
    else:
        if is_protected(filename):
            os.remove(tmp_file)
            return
        out_path = os.path.join(dst_root, filename)
        shutil.move(tmp_file, out_path)

    shutil.rmtree(tmp_dir, ignore_errors=True)


def launch_game(base: str) -> bool:
    exe = os.path.join(base, EXE_NAME)
    if not os.path.isfile(exe):
        messagebox.showerror('HMBTN M3', f'{EXE_NAME} tidak ditemukan di:\n{base}')
        return False
    subprocess.Popen([exe], cwd=base)
    return True


class LauncherApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.base = app_dir()
        self.manifest = None
        self.pending = {}

        root.title('Harvest Moon BTN M3 — OTA Launcher')
        root.geometry('460x220')
        root.resizable(False, False)

        frame = ttk.Frame(root, padding=16)
        frame.pack(fill='both', expand=True)

        ttk.Label(frame, text='Harvest Moon: Back to Nature M3', font=('Segoe UI', 12, 'bold')).pack(anchor='w')
        self.status_var = tk.StringVar(value='Memeriksa update dari GitHub...')
        ttk.Label(frame, textvariable=self.status_var, wraplength=420).pack(anchor='w', pady=(6, 10))

        self.progress = ttk.Progressbar(frame, mode='determinate', maximum=100)
        self.progress.pack(fill='x', pady=(0, 8))

        self.detail_var = tk.StringVar(value='')
        ttk.Label(frame, textvariable=self.detail_var, foreground='#555').pack(anchor='w', pady=(0, 12))

        btns = ttk.Frame(frame)
        btns.pack(fill='x')
        self.btn_update = ttk.Button(btns, text='Update & Main', state='disabled', command=self.start_update)
        self.btn_update.pack(side='left')
        self.btn_play = ttk.Button(btns, text='Main Sekarang', command=self.play_now)
        self.btn_play.pack(side='right')

        threading.Thread(target=self.check_updates, daemon=True).start()

    def set_status(self, msg: str):
        self.root.after(0, lambda: self.status_var.set(msg))

    def set_progress(self, pct: float, done: int, total: int):
        def _apply():
            self.progress['value'] = pct
            if total > 0:
                self.detail_var.set(f'{done / (1024 * 1024):.1f} / {total / (1024 * 1024):.1f} MB ({pct:.0f}%)')
            else:
                self.detail_var.set('')
        self.root.after(0, _apply)

    def check_updates(self):
        local = load_local_versions(self.base)
        try:
            self.manifest = fetch_manifest()
        except Exception as e:
            self.set_status(f'Mode offline / tidak bisa cek update ({e}).')
            return

        comps = self.manifest.get('components', {})
        pending = {}
        for name, comp in comps.items():
            if not comp.get('url') or not comp.get('sha256'):
                continue
            if local.get(name) != comp.get('version'):
                pending[name] = comp

        self.pending = pending
        notes = self.manifest.get('notes', '')
        ver = self.manifest.get('version', '?')
        if pending:
            names = ', '.join(pending.keys())
            msg = f'Update v{ver} tersedia untuk: {names}'
            if notes:
                msg += f'\n{notes}'
            self.set_status(msg)
            self.root.after(0, lambda: self.btn_update.configure(state='normal'))
        else:
            self.set_status(f'Sudah versi terbaru (v{ver}). Siap dimainkan!')

    def start_update(self):
        self.btn_update.configure(state='disabled')
        self.btn_play.configure(state='disabled')
        threading.Thread(target=self._run_update, daemon=True).start()

    def _run_update(self):
        local = load_local_versions(self.base)
        try:
            for name, comp in self.pending.items():
                apply_component(self.base, name, comp, self.set_progress, self.set_status)
                local[name] = comp.get('version')
                save_local_versions(self.base, local)
            self.set_progress(100, 0, 0)
            self.set_status('Update selesai! Membuka game...')
            self.root.after(400, self.play_now)
        except Exception as e:
            self.set_status(f'Update gagal: {e}')
            self.root.after(0, lambda: self.btn_update.configure(state='normal'))
            self.root.after(0, lambda: self.btn_play.configure(state='normal'))

    def play_now(self):
        if launch_game(self.base):
            self.root.destroy()


def main():
    root = tk.Tk()
    LauncherApp(root)
    root.mainloop()


if __name__ == '__main__':
    main()
