"""Bukuma Cacao Easy Start. Standard-library-only, non-destructive launcher.
Place this and BUKUMA_HOME.bat next to the existing app.py.
"""
from __future__ import annotations

import os
import re
import shutil
import ctypes
import socket
import subprocess
import sys
import threading
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
# DPI awareness MUST be requested before the first Tk window is created.
# Otherwise Windows may stretch the complete window like a bitmap.
def enable_windows_dpi_awareness():
    if sys.platform != 'win32':
        return
    try:
        # System-DPI aware is the most compatible DPI mode for Tk 8.6.
        result = ctypes.windll.shcore.SetProcessDpiAwareness(1)
        if result in (0, -2147024891):  # success, or already DPI-aware
            return
    except (AttributeError, OSError):
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except (AttributeError, OSError):
        pass


enable_windows_dpi_awareness()

import tkinter as tk
import tkinter.font as tkfont
from tkinter import messagebox, ttk

# Deliberately avoid explicit Segoe UI: font substitutions on some Windows
# machines can render it condensed, heavy, or hard to read.
FONT = 'Tahoma' if sys.platform == 'win32' else 'DejaVu Sans'

ROOT = Path(__file__).resolve().parent
BG = '#f7f3ed'
SURFACE = '#ffffff'
COCOA = '#503421'
ACCENT = '#865437'
TEXT = '#32261e'
MUTED = '#63554d'
BORDER = '#e5d8cc'
GREEN = '#28784e'
RED = '#b7443c'
AMBER = '#9a691f'


def config_values(root: Path) -> dict[str, str]:
    """Read known settings from an existing BAT file without executing it."""
    values = {}
    config = root / 'db_config.bat'
    if not config.is_file():
        return values
    try:
        lines = config.read_text(encoding='utf-8-sig', errors='replace').splitlines()
    except OSError:
        return values
    for line in lines:
        match = re.match(r'^\s*@?set\s+(?:"([^"=]+)=([^"]*)"|([^=\s]+)=(.*))\s*$', line, re.I)
        if match:
            key = (match.group(1) or match.group(3) or '').strip().upper()
            if key in {'DB_HOST', 'DB_PORT', 'DB_NAME', 'DB_USER', 'DB_PASS',
                       'FLASK_HOST', 'FLASK_PORT', 'XAMPP_DIR'}:
                values[key] = (match.group(2) if match.group(1) is not None else match.group(4)).strip()
    return values


def settings(root: Path) -> dict[str, str]:
    # Environment overrides BAT configuration, matching the website's normal settings.
    return {**config_values(root), **{key: v for key, v in os.environ.items()
             if key.upper() in {'DB_HOST', 'DB_PORT', 'FLASK_HOST', 'FLASK_PORT', 'XAMPP_DIR'}}}


def safe_port(raw: str, fallback: int) -> int:
    try:
        number = int(raw)
        return number if 1 <= number <= 65535 else fallback
    except (ValueError, TypeError):
        return fallback


def probe_port(host: str, port: int, timeout: float = .6) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


def health_code(host: str, port: int) -> int | None:
    url = f'http://{host}:{port}/health'
    try:
        with urllib.request.urlopen(url, timeout=1.5) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except Exception:
        return None


def find_xampp(root: Path, cfg: dict[str, str]) -> Path | None:
    possible = [cfg.get('XAMPP_DIR'), r'C:\xampp', r'D:\xampp']
    for entry in possible:
        if entry:
            base = Path(entry.strip('"'))
            control = base / 'xampp-control.exe'
            if control.is_file():
                return control
    return None


def local_url(host: str, port: int, path: str = '/') -> str:
    # Opening a local URL only, even when Flask is configured on 0.0.0.0.
    local_host = '127.0.0.1' if host in ('0.0.0.0', '::', 'localhost', '') else host
    return f'http://{local_host}:{port}{path}'


def find_chromium_browser() -> Path | None:
    """Find a Chromium browser that supports separate user-data directories.

    Never launch a shared browser session for role-specific logins:
    it could silently replace the user's currently logged-in staff/admin cookie.
    """
    if sys.platform != 'win32':
        return None
    pf = os.environ.get('PROGRAMFILES', r'C:\Program Files')
    pfx86 = os.environ.get('PROGRAMFILES(X86)', r'C:\Program Files (x86)')
    local = os.environ.get('LOCALAPPDATA', str(Path.home() / 'AppData' / 'Local'))
    candidates = [
        Path(pf) / 'Google' / 'Chrome' / 'Application' / 'chrome.exe',
        Path(pfx86) / 'Google' / 'Chrome' / 'Application' / 'chrome.exe',
        Path(local) / 'Google' / 'Chrome' / 'Application' / 'chrome.exe',
        Path(pf) / 'Microsoft' / 'Edge' / 'Application' / 'msedge.exe',
        Path(pfx86) / 'Microsoft' / 'Edge' / 'Application' / 'msedge.exe',
        Path(local) / 'Microsoft' / 'Edge' / 'Application' / 'msedge.exe',
    ]
    for program in ('chrome.exe', 'msedge.exe'):
        located = shutil.which(program)
        if located:
            candidates.append(Path(located))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def role_browser_command(browser: Path, role: str, host: str, port: int,
                         app_data: Path) -> tuple[list[str], Path]:
    """Return a browser launch command with its own persistent cookie jar.

    Staff and Admin MUST use distinct profiles, not tabs or incognito windows.
    Only the local Flask service is opened. Nothing changes Flask authentication.
    """
    if role not in ('admin', 'staff'):
        raise ValueError('Unsupported account role')
    folder = app_data / 'BukumaCacao' / 'BrowserProfiles' / role
    uri = local_url(host, port, '/login?for=' + role)
    return ([str(browser), f'--user-data-dir={folder}', '--new-window',
             '--no-first-run', uri], folder)


class Home(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('Bukuma Cacao | Easy Start')
        self.configure(bg=BG)
        self.minsize(740, 540)
        self.geometry('1020x790')
        # Use standard readable UI fonts throughout, including message widgets.
        for family_name in ('TkDefaultFont', 'TkTextFont', 'TkHeadingFont',
                            'TkMenuFont', 'TkCaptionFont'):
            try:
                tkfont.nametofont(family_name, root=self).configure(family=FONT, size=10)
            except tk.TclError:
                pass
        self.option_add('*Font', '{%s} 10' % FONT)
        self.cfg = settings(ROOT)
        self.db_host = self.cfg.get('DB_HOST', '127.0.0.1')
        self.db_port = safe_port(self.cfg.get('DB_PORT', '3306'), 3306)
        self.web_host = self.cfg.get('FLASK_HOST', '127.0.0.1')
        self.web_port = safe_port(self.cfg.get('FLASK_PORT', '5000'), 5000)
        self.probe_host = '127.0.0.1' if self.web_host in ('0.0.0.0','::','localhost') else self.web_host
        self._working = False
        self._status_db = False
        self._status_web = False
        self._build()
        self.after(200, self.refresh_status)
        self.after(8000, self._auto_refresh)

    def _label(self, parent, text, size=11, color=TEXT, bold=False, **kwargs):
        return tk.Label(parent, text=text, font=(FONT, size, 'bold' if bold else 'normal'),
                        fg=color, bg=kwargs.pop('bg', BG), **kwargs)

    def _button(self, parent, text, action, kind='default', width=None):
        colors = {'default':(COCOA,'white'), 'light':('#ede1d5',COCOA), 'outline':(SURFACE,COCOA), 'green':(GREEN,'white')}
        bg,fg = colors[kind]
        return tk.Button(parent, text=text, command=action, width=width,
                         bg=bg, fg=fg, activebackground=ACCENT, activeforeground='white',
                         font=(FONT, 10, 'bold'), pady=11, padx=12, relief='flat',
                         cursor='hand2', borderwidth=1, highlightthickness=0)

    def _card(self, parent, title, description, buttons):
        card = tk.Frame(parent, bg=SURFACE, highlightbackground=BORDER, highlightthickness=1)
        card.pack(fill='x', pady=(0,11))
        inner = tk.Frame(card,bg=SURFACE)
        inner.pack(fill='x', padx=18, pady=13)
        self._label(inner,title,12,COCOA,True,bg=SURFACE).pack(anchor='w')
        self._label(inner,description,10,MUTED,bg=SURFACE,wraplength=800,justify='left').pack(anchor='w',pady=(3,10))
        controls = tk.Frame(inner,bg=SURFACE)
        controls.pack(anchor='w',fill='x')
        for title, fn, kind in buttons:
            self._button(controls,title,fn,kind).pack(side='left',padx=(0,8),pady=(0,2))

    def _build(self):
        top = tk.Frame(self,bg=COCOA)
        top.pack(fill='x')
        self._label(top,'Bukuma Cacao  /  Easy Start',19,'white',True,bg=COCOA).pack(anchor='w',padx=27,pady=(20,3))
        self._label(top,'One place to open your website, manage services and locate project files.',10,'#e5d3c4',bg=COCOA).pack(anchor='w',padx=28,pady=(0,20))
        # Responsive, scrollable content: keeps Project Files usable when
        # Windows display scale is 125%-200% or the window is short.
        body = tk.Frame(self, bg=BG)
        body.pack(fill='both', expand=True)
        canvas = tk.Canvas(body, bg=BG, borderwidth=0, highlightthickness=0)
        scrollbar = ttk.Scrollbar(body, orient='vertical', command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='right', fill='y')
        canvas.pack(side='left', fill='both', expand=True)
        main = tk.Frame(canvas, bg=BG, padx=24, pady=18)
        content_id = canvas.create_window((0, 0), window=main, anchor='nw')
        main.bind('<Configure>', lambda event: canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.bind('<Configure>', lambda event: canvas.itemconfigure(content_id, width=event.width))
        # Windows wheel units are 120; Linux uses Button-4/Button-5.
        def on_wheel(event):
            amount = -int(event.delta / 120) if event.delta else 0
            if amount == 0 and event.delta:
                amount = -1 if event.delta > 0 else 1
            canvas.yview_scroll(amount, 'units')
        canvas.bind_all('<MouseWheel>', on_wheel)
        canvas.bind_all('<Button-4>', lambda event: canvas.yview_scroll(-1, 'units'))
        canvas.bind_all('<Button-5>', lambda event: canvas.yview_scroll(1, 'units'))

        self._label(main,'Project status',10,ACCENT,True).pack(anchor='w')
        status = tk.Frame(main,bg=SURFACE,highlightbackground=BORDER,highlightthickness=1)
        status.pack(fill='x',pady=(7,12))
        left = tk.Frame(status,bg=SURFACE)
        left.pack(side='left',expand=True,fill='x',padx=(17,4),pady=13)
        right = tk.Frame(status,bg=SURFACE)
        right.pack(side='left',expand=True,fill='x',padx=(4,12),pady=13)
        self.db_state = self._label(left,'MySQL: Checking...',12,MUTED,True,bg=SURFACE)
        self.db_state.pack(anchor='w')
        self._label(left,f'{self.db_host}:{self.db_port}',9,MUTED,bg=SURFACE).pack(anchor='w')
        self.web_state = self._label(right,'Website: Checking...',12,MUTED,True,bg=SURFACE)
        self.web_state.pack(anchor='w')
        self._label(right,f'{self.probe_host}:{self.web_port}',9,MUTED,bg=SURFACE).pack(anchor='w')
        self._button(status,'Refresh',self.refresh_status,'light').pack(side='right',padx=12)

        self._card(main,'Start working','Open your site or start the existing Flask application without launching a duplicate.',[
            ('Open Website', lambda:self.open_page('/'), 'default'),
            ('Start Website',self.start_website,'green'),
            ('Control Center',self.open_control_center,'light'),
        ])
        self._card(main,'Quick pages','Admin and Staff open in separate browser profiles. Both can stay logged in at the same time.',[
            ('Admin Login', lambda:self.open_role_login('admin'),'default'),
            ('Staff Login', lambda:self.open_role_login('staff'),'default'),
            ('Sales Reports',lambda:self.open_page('/reports'),'outline'),
            ('Products',lambda:self.open_page('/inventory'),'outline'),
        ])
        self._card(main,'Database and diagnostics','XAMPP manages the existing MariaDB process. Never reset or delete the data folder.',[
            ('Open XAMPP',self.open_xampp,'default'),
            ('MySQL Error Log',self.open_mysql_log,'light'),
            ('Run Diagnosis',self.run_diagnosis,'outline'),
        ])
        self._card(main,'Project files','Everything remains where it is. Quickly open folders without rearranging code or records.',[
            ('Project Folder',lambda:self.open_folder(ROOT),'default'),
            ('Templates',lambda:self.open_folder(ROOT/'templates'),'outline'),
            ('Static Assets',lambda:self.open_folder(ROOT/'static'),'outline'),
            ('Backups',self.open_backups,'light'),
        ])
        self.info = tk.StringVar(value=f'Project: {ROOT}')
        self._label(main,'No files, database tables, or services are deleted automatically.',10,MUTED).pack(anchor='w',pady=(0,6))
        self._label(main,'Project: '+str(ROOT),9,MUTED,wraplength=800,justify='left').pack(anchor='w')
        self._label(main,'Status: '+('app.py found' if (ROOT/'app.py').is_file() else 'app.py NOT FOUND - move launcher next to app.py'),9,
                    GREEN if (ROOT/'app.py').is_file() else RED).pack(anchor='w',pady=(3,0))

    def _auto_refresh(self):
        if self.winfo_exists():
            self.refresh_status()
            self.after(8000,self._auto_refresh)

    def refresh_status(self):
        if self._working:
            return
        self._working = True
        def check():
            db = probe_port(self.db_host,self.db_port)
            web = probe_port(self.probe_host,self.web_port)
            code = health_code(self.probe_host,self.web_port) if web else None
            try:self.after(0,lambda:self._show_status(db,web,code))
            except RuntimeError:pass
        threading.Thread(target=check,daemon=True).start()

    def _show_status(self,db,web,code):
        self._working = False
        self._status_db = db
        self._status_web = web
        self.db_state.configure(text='MySQL: Listening' if db else 'MySQL: Offline',fg=GREEN if db else RED)
        if not web: text,color = 'Website: Offline',RED
        elif code==200: text,color = 'Website: Healthy',GREEN
        elif code is None: text,color = 'Website: Port occupied (unverified)',AMBER
        else: text,color = f'Website: Needs attention (HTTP {code})',AMBER
        self.web_state.configure(text=text,fg=color)

    def open_role_login(self, role: str):
        """Open a role-specific browser profile; never reuse the other role's cookie."""
        if not self._status_web:
            if not messagebox.askyesno('Website not confirmed',
                                       'The website is not currently confirmed healthy. Open the login anyway?'):
                return
        browser = find_chromium_browser()
        if browser is None:
            messagebox.showwarning(
                'Separate account browser required',
                'Could not find Google Chrome or Microsoft Edge.\n\n'
                'To use Admin and Staff simultaneously, open Admin in a separate browser profile '
                '(not another tab) and leave Staff in the current profile.\n\n'
                'Neither account has been signed out.')
            return
        local_app_data = Path(os.environ.get('LOCALAPPDATA', str(Path.home() / 'AppData' / 'Local')))
        args, folder = role_browser_command(browser, role, self.web_host, self.web_port,
                                            local_app_data)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            # This browser owns only its own cookie storage. No website or DB changes.
            subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, ValueError) as exc:
            messagebox.showerror('Could not open ' + role.title() + ' login',
                                 'Browser profile could not be launched.\n\n' + str(exc))

    def open_page(self,path):
        # Only local links, never imported customer URLs.
        if not self._status_web:
            if not messagebox.askyesno('Website not confirmed','The website is not currently responding. Open this URL anyway?'):
                return
        webbrowser.open(local_url(self.web_host,self.web_port,path))

    def start_website(self):
        if not (ROOT/'app.py').is_file():
            messagebox.showerror('Project not found',f'No app.py in {ROOT}. Move the launcher beside your app.py.')
            return
        if probe_port(self.probe_host,self.web_port):
            messagebox.showinfo('Website already running','Port is already in use. Another process may be running the website. Do not start a duplicate. Use Open Website or Control Center.')
            self.refresh_status()
            return
        if not probe_port(self.db_host,self.db_port):
            messagebox.showwarning('Start MySQL first','MySQL is not listening. Open XAMPP and start MySQL before starting the website. If it fails, check MySQL Error Log.')
            return
        candidate = ROOT/'.venv'/'Scripts'/'python.exe'
        executable = candidate if candidate.is_file() else Path(sys.executable).with_name('python.exe')
        if not executable.is_file(): executable = Path(sys.executable)
        env = dict(os.environ)
        for key,value in self.cfg.items():
            if key in {'DB_HOST','DB_PORT','DB_NAME','DB_USER','DB_PASS','FLASK_HOST','FLASK_PORT'}:
                env[key] = value
        try:
            # Dedicated console lets the user see errors and close the server normally.
            flags = subprocess.CREATE_NEW_CONSOLE if sys.platform=='win32' else 0
            subprocess.Popen([str(executable),'-u',str(ROOT/'app.py')],cwd=str(ROOT),env=env,creationflags=flags)
            messagebox.showinfo('Website starting','Flask was launched in its own command window. Keep that window open while using the site. Refresh status in a moment.')
            self.after(1600,self.refresh_status)
        except Exception as exc:
            messagebox.showerror('Could not launch Flask',str(exc))

    def open_control_center(self):
        paths = [ROOT/'START_CONTROL_CENTER.bat',ROOT/'Bukuma_Control_Center'/'START_CONTROL_CENTER.bat',ROOT/'bukuma_control_center'/'START_CONTROL_CENTER.bat']
        for path in paths:
            if path.is_file():
                self._open(path)
                return
        if (ROOT/'bukuma_control_center'/'__main__.py').is_file():
            interpreter = ROOT/'.venv'/'Scripts'/'python.exe'
            if interpreter.is_file():
                try:
                    subprocess.Popen([str(interpreter),'-m','bukuma_control_center','--project',str(ROOT)],cwd=str(ROOT),creationflags=subprocess.CREATE_NEW_CONSOLE if sys.platform=='win32' else 0)
                    return
                except OSError as exc:messagebox.showerror('Control Center error',str(exc));return
        messagebox.showwarning('Control Center missing','Could not find START_CONTROL_CENTER.bat in the project folder.')

    def open_xampp(self):
        path = find_xampp(ROOT,self.cfg)
        if path:self._open(path)
        else:messagebox.showwarning('XAMPP not found','Could not find xampp-control.exe at C:\\xampp or the configured XAMPP_DIR. Open XAMPP manually.')

    def open_mysql_log(self):
        path = find_xampp(ROOT,self.cfg)
        if not path:
            messagebox.showwarning('XAMPP not found','Cannot find the XAMPP directory.'); return
        data = path.parent/'mysql'/'data'
        paths = [data/'mysql_error.log',*data.glob('*.err')]
        candidates = [p for p in paths if p.is_file()]
        if not candidates:
            messagebox.showwarning('No log found',f'No .err or mysql_error.log found in {data}'); return
        log = max(candidates,key=lambda p:p.stat().st_mtime)
        self._open(log)

    def run_diagnosis(self):
        path = ROOT/'RUN_BUKUMA_DIAGNOSIS.bat'
        if not path.is_file():
            messagebox.showwarning('Diagnostic script missing','RUN_BUKUMA_DIAGNOSIS.bat not found in the project folder.');return
        if not messagebox.askyesno('Run diagnosis?','Open the existing read-only Bukuma diagnosis tool?'):
            return
        self._open(path)

    def open_backups(self):
        folder = ROOT/'_sales_report_backups'
        if not folder.is_dir():
            messagebox.showinfo('Backups folder',f'The optional sales report backup folder is not present:\n{folder}\n\nNo files have been moved.')
            return
        self.open_folder(folder)

    def open_folder(self,path):
        if not path.is_dir():
            messagebox.showwarning('Folder not found',f'No such folder: {path}')
            return
        self._open(path)

    def _open(self,path):
        try:
            if sys.platform=='win32':os.startfile(str(path))
            else:messagebox.showinfo('Windows launcher',f'Open on your Windows PC:\n{path}')
        except OSError as exc:messagebox.showerror('Could not open',str(exc))


if __name__=='__main__':
    if not (ROOT/'app.py').is_file():
        # Keep the window usable, but explain the folder issue rather than guessing.
        pass
    Home().mainloop()
