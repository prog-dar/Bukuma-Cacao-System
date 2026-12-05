"""Tkinter UI. Worker threads communicate exclusively through a Queue."""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import font as tkfont
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from .display import enable_dpi_awareness
from .theme import color, load_theme, save_theme, recolor_widgets
from .dependencies import check_node_requirements, check_python_requirements
from .discovery import discover_project, select_python, mysql_paths, load_configuration
from .model import ProjectMap, safe_service_view
from .runtime import ServiceManager, Status, port_open

BG = '#f5f3f0'
WHITE = '#ffffff'
INK = '#2d201a'
BROWN = '#593a2b'
ACCENT = '#a56a44'
MUTED = '#786a63'
BORDER = '#ded5cd'
GREEN = '#157b54'
RED = '#b43b3b'
AMBER = '#ad6a18'
UI_FONT = 'Arial' if os.name == 'nt' else 'DejaVu Sans'
MONO = 'Consolas' if os.name == 'nt' else 'DejaVu Sans Mono'


class Dashboard(tk.Tk):
    def __init__(self, project: Path):
        enable_dpi_awareness()
        super().__init__()
        for name in ('TkDefaultFont', 'TkTextFont', 'TkMenuFont', 'TkHeadingFont'):
            tkfont.nametofont(name).configure(family=UI_FONT, size=10, weight='normal')
        self.title('Bukuma Control Center · Development Operations')
        scale = max(1.0, self.winfo_fpixels('1i') / 96.0)
        width = min(round(1160 * scale), self.winfo_screenwidth() - 40)
        height = min(round(770 * scale), self.winfo_screenheight() - 80)
        self.geometry(f'{width}x{height}')
        self.minsize(min(round(880 * scale), width), min(round(640 * scale), height))
        self.configure(bg=BG)
        self.events: queue.Queue = queue.Queue()
        self.project: ProjectMap = discover_project(project)
        self.manager = ServiceManager(self.project.services, self.events)
        self.selected = self.project.services[-1].id if self.project.services else None
        self.logs: list[tuple[str, str]] = []
        self.log_filter = tk.StringVar(value='All services')
        self._refreshing_dependencies = False
        self._stopping_for_exit = False
        self._closed = False
        self._last_states: dict[str, str] = {}
        self.theme_mode = load_theme()
        self._configure_styles()
        self._make_ui()
        self.apply_theme()
        self.populate()
        self.after(120, self.drain)
        self._monitor_alive = True
        self._monitor_generation = 1
        threading.Thread(target=self._monitor, args=(self._monitor_generation,), daemon=True).start()
        self._file_offsets = {}
        threading.Thread(target=self._tail_logs, args=(self._monitor_generation,), daemon=True).start()
        self.protocol('WM_DELETE_WINDOW', self.close_panel)
        self.manager.log('panel', f'Scanned project (read-only): {self.project.root}')
        for warning in self.project.warnings:
            self.manager.log('panel', 'NOTE: ' + warning)

    def _configure_styles(self):
        style = ttk.Style(self)
        style.theme_use('clam')
        style.configure('TNotebook', background=BG, borderwidth=0)
        style.configure('TNotebook.Tab', background='#e9e0d7', foreground=INK, padding=(18, 10), font=(UI_FONT, 10, 'bold'))
        style.map('TNotebook.Tab', background=[('selected', WHITE)])
        style.configure('Treeview', rowheight=max(36, tkfont.nametofont('TkDefaultFont').metrics('linespace') + 16), font=(UI_FONT, 10), background=WHITE,
                        foreground=INK, fieldbackground=WHITE, borderwidth=0)
        style.configure('Treeview.Heading', background='#e9e0d7', foreground=BROWN,
                        font=(UI_FONT, 10, 'bold'), relief='flat')
        style.map('Treeview', background=[('selected', '#f4e6d9')], foreground=[('selected', INK)])
        style.configure('TCombobox', padding=5)

    def apply_theme(self):
        recolor_widgets(self, self.theme_mode)
        c = lambda value, option='background': color(value, option, self.theme_mode)
        style = ttk.Style(self)
        style.configure('TNotebook', background=c(BG))
        style.configure('TNotebook.Tab', background=c('#e9e0d7'), foreground=c(INK, 'foreground'))
        style.map('TNotebook.Tab', background=[('selected', c(WHITE)), ('active', c('#eee7e0'))],
                  foreground=[('selected', c(INK, 'foreground')), ('active', c(INK, 'foreground'))])
        style.configure('Treeview', background=c(WHITE), fieldbackground=c(WHITE), foreground=c(INK, 'foreground'))
        style.configure('Treeview.Heading', background=c('#e9e0d7'), foreground=c(BROWN, 'foreground'))
        style.map('Treeview.Heading', background=[('active', c('#eee7e0'))])
        style.map('Treeview', background=[('selected', c('#f4e6d9'))], foreground=[('selected', c(INK, 'foreground'))])
        style.configure('TCombobox', fieldbackground=c(WHITE), background=c('#eee7e0'), foreground=c(INK, 'foreground'), arrowcolor=c(INK, 'foreground'))
        style.map('TCombobox', fieldbackground=[('readonly', c(WHITE))], foreground=[('readonly', c(INK, 'foreground'))], selectbackground=[('readonly', c('#f4e6d9'))], selectforeground=[('readonly', c(INK, 'foreground'))])
        for orient in ('Vertical', 'Horizontal'):
            style.configure(orient+'.TScrollbar', background=c('#e9e0d7'), troughcolor=c(BG), arrowcolor=c(INK, 'foreground'))
            style.map(orient+'.TScrollbar', background=[('active', c('#eee7e0'))])
        self.option_add('*TCombobox*Listbox.background', c(WHITE))
        self.option_add('*TCombobox*Listbox.foreground', c(INK, 'foreground'))
        self.option_add('*TCombobox*Listbox.selectBackground', c('#f4e6d9'))
        self.option_add('*TCombobox*Listbox.selectForeground', c(INK, 'foreground'))
        # Update an already-created dropdown as well as future ones.
        try:
            popup = self.tk.call('ttk::combobox::PopdownWindow', self.log_combo)
            self.tk.call(str(popup)+'.f.l', 'configure', '-background', c(WHITE), '-foreground', c(INK, 'foreground'), '-selectbackground', c('#f4e6d9'), '-selectforeground', c(INK, 'foreground'))
        except tk.TclError:
            pass  # Some Tk versions create the dropdown only when opened.
        for tag, value in (('ok', GREEN), ('warn', AMBER), ('bad', RED)):
            self.servicetree.tag_configure(tag, foreground=c(value, 'foreground'))
        self.theme_button.configure(text='Light mode' if self.theme_mode == 'dark' else 'Dark mode')

    def toggle_theme(self):
        self.theme_mode = 'dark' if self.theme_mode == 'light' else 'light'
        self.apply_theme()
        try:
            save_theme(self.theme_mode)
        except OSError:
            self.manager.log('panel', 'Appearance changed, but could not save the preference for the next launch.')

    def _button(self, parent, title, command, primary=False, destructive=False):
        color = RED if destructive else (BROWN if primary else '#eee7e0')
        fg = WHITE if primary or destructive else INK
        return tk.Button(parent, text=title, command=command, bg=color, fg=fg,
                         activebackground=ACCENT, activeforeground=WHITE,
                         relief='flat', bd=0, padx=14, pady=8,
                         font=(UI_FONT, 10), cursor='hand2')

    def _make_ui(self):
        header = tk.Frame(self, bg=BROWN, height=95)
        header.pack(fill='x')
        left = tk.Frame(header, bg=BROWN)
        left.pack(side='left', padx=25, pady=15)
        tk.Label(left, text='BUKUMA  /  CONTROL CENTER', bg=BROWN, fg=WHITE,
                 font=(UI_FONT, 18, 'bold')).pack(anchor='w')
        tk.Label(left, text='Project-aware service manager  ·  Desktop development workspace', bg=BROWN,
                 fg='#e3d4c9', font=(UI_FONT, 10)).pack(anchor='w', pady=(2, 0))
        tools = tk.Frame(self, bg=BG)
        tools.pack(fill='x', padx=22, pady=(10, 0))
        self._button(tools, 'Choose Project', self.choose_project).pack(side='left', padx=4)
        self._button(tools, 'Open Website', self.open_website).pack(side='left', padx=4)
        self._button(tools, 'Open XAMPP', self.open_xampp).pack(side='left', padx=4)
        self.theme_button = self._button(tools, 'Dark mode', self.toggle_theme)
        self.theme_button.pack(side='right', padx=4)
        top = tk.Frame(self, bg=BG)
        top.pack(fill='x', padx=22, pady=(13, 7))
        self.path_label = tk.Label(top, text='', bg=BG, fg=MUTED, anchor='w', font=(UI_FONT, 9))
        self.path_label.pack(side='left', fill='x', expand=True)
        self.summary_label = tk.Label(top, text='', bg=BG, fg=BROWN, font=(UI_FONT, 10, 'bold'))
        self.summary_label.pack(side='right')
        actionbar = tk.Frame(self, bg=BG)
        actionbar.pack(fill='x', padx=22, pady=(0, 10))
        self._button(actionbar, '▶  Start All', lambda:self.command_service('start'), True).pack(side='left', padx=(0, 6))
        self._button(actionbar, '■  Stop All', lambda:self.command_service('stop')).pack(side='left', padx=6)
        self._button(actionbar, '↻  Restart All', lambda:self.command_service('restart')).pack(side='left', padx=6)
        self._button(actionbar, '⟳  Refresh', self.manual_refresh).pack(side='left', padx=6)
        self._button(actionbar, 'Check Dependencies', self.check_dependencies).pack(side='right')
        self.tabs = ttk.Notebook(self)
        self.tabs.pack(fill='both', expand=True, padx=20, pady=(0, 16))
        self.overview = tk.Frame(self.tabs, bg=BG)
        self.deptab = tk.Frame(self.tabs, bg=BG)
        self.logtab = tk.Frame(self.tabs, bg=BG)
        self.maptab = tk.Frame(self.tabs, bg=BG)
        for name, tab in [('Services', self.overview), ('Dependencies', self.deptab), ('Live Logs', self.logtab), ('System Map', self.maptab)]:
            self.tabs.add(tab, text=name)
        self._build_services()
        self._build_dependencies()
        self._build_logs()
        self._build_map()

    def _build_services(self):
        box = tk.Frame(self.overview, bg=WHITE, highlightbackground=BORDER, highlightthickness=1)
        box.pack(fill='both', expand=True, padx=4, pady=8)
        tk.Label(box, text='Discovered services', bg=WHITE, fg=INK,
                 font=(UI_FONT, 14, 'bold')).pack(anchor='w', padx=18, pady=(16, 2))
        tk.Label(box, text='Only services detected from project files appear here. External processes are never force-stopped.',
                 bg=WHITE, fg=MUTED, font=(UI_FONT, 9)).pack(anchor='w', padx=18, pady=(0, 10))
        tableholder = tk.Frame(box, bg=WHITE)
        tableholder.pack(fill='both', expand=True, padx=18)
        columns = ('service', 'state', 'address', 'pid', 'dependencies')
        self.servicetree = ttk.Treeview(tableholder, columns=columns, show='headings', selectmode='browse', height=7)
        for column, title, width in [('service','Component',275), ('state','Status',155), ('address','Host / Port',205), ('pid','PID',80), ('dependencies','Starts after',185)]:
            self.servicetree.heading(column, text=title)
            self.servicetree.column(column, width=width, anchor='w', stretch=True)
        self.servicetree.pack(fill='both', expand=True, side='left')
        scroll = ttk.Scrollbar(tableholder, orient='vertical', command=self.servicetree.yview)
        scroll.pack(side='right', fill='y')
        self.servicetree.configure(yscrollcommand=scroll.set)
        self.servicetree.tag_configure('ok', foreground=GREEN)
        self.servicetree.tag_configure('warn', foreground=AMBER)
        self.servicetree.tag_configure('bad', foreground=RED)
        self.servicetree.bind('<<TreeviewSelect>>', self._selected_service)
        details = tk.Frame(box, bg='#faf7f3', highlightbackground=BORDER, highlightthickness=1)
        details.pack(fill='x', padx=18, pady=14)
        self.detail_name = tk.Label(details, text='Select a service', bg='#faf7f3', fg=INK,
                                    font=(UI_FONT, 13, 'bold'))
        self.detail_name.pack(anchor='w', padx=16, pady=(10, 2))
        self.detail_text = tk.Label(details, text='', bg='#faf7f3', fg=MUTED, justify='left', anchor='w',
                                    wraplength=1000, font=(UI_FONT, 9))
        self.detail_text.pack(anchor='w', padx=16, pady=(0, 6))
        bar = tk.Frame(details, bg='#faf7f3')
        bar.pack(anchor='w', padx=16, pady=(0, 12))
        self.start_button = self._button(bar, 'Start', lambda:self.command_service('start', self.selected), True)
        self.start_button.pack(side='left', padx=(0, 6))
        self.stop_button = self._button(bar, 'Stop', lambda:self.command_service('stop', self.selected))
        self.stop_button.pack(side='left', padx=6)
        self.restart_button = self._button(bar, 'Restart', lambda:self.command_service('restart', self.selected))
        self.restart_button.pack(side='left', padx=6)
        self._button(bar, 'View Logs', self.show_selected_logs).pack(side='left', padx=6)
        self._button(bar, 'Status Check', self.manual_refresh).pack(side='left', padx=6)

    def _build_dependencies(self):
        outer = tk.Frame(self.deptab, bg=WHITE, highlightbackground=BORDER, highlightthickness=1)
        outer.pack(fill='both', expand=True, padx=4, pady=8)
        tk.Label(outer, text='Project dependencies', bg=WHITE, fg=INK, font=(UI_FONT, 14, 'bold')).pack(anchor='w', padx=18, pady=(16, 2))
        tk.Label(outer, text='Checks the interpreter your service will actually use. Nothing is installed automatically.',
                 bg=WHITE, fg=MUTED, font=(UI_FONT, 9)).pack(anchor='w', padx=18, pady=(0, 14))
        tableholder = tk.Frame(outer, bg=WHITE)
        tableholder.pack(fill='both', expand=True, padx=18)
        self.deptree = ttk.Treeview(tableholder, columns=('service','name','required','installed','status'), show='headings', height=11)
        for c, title, width in [('service','Service',185),('name','Package',200),('required','Required',180),('installed','Installed',135),('status','Status',200)]:
            self.deptree.heading(c, text=title)
            self.deptree.column(c, width=width, stretch=True)
        self.deptree.pack(side='left', fill='both', expand=True)
        scroll = ttk.Scrollbar(tableholder, orient='vertical', command=self.deptree.yview)
        scroll.pack(side='right', fill='y')
        self.deptree.configure(yscrollcommand=scroll.set)
        bar = tk.Frame(outer, bg=WHITE)
        bar.pack(fill='x', padx=18, pady=14)
        self._button(bar, 'Check All', self.check_dependencies, primary=True).pack(side='left', padx=(0, 8))
        self._button(bar, 'Create Python .venv', self.create_venv).pack(side='left', padx=8)
        self._button(bar, 'Install Python Requirements', self.install_python).pack(side='left', padx=8)
        self._button(bar, 'Install Node Dependencies', self.install_node).pack(side='left', padx=8)

    def _build_logs(self):
        outer = tk.Frame(self.logtab, bg=WHITE, highlightbackground=BORDER, highlightthickness=1)
        outer.pack(fill='both', expand=True, padx=4, pady=8)
        bar = tk.Frame(outer, bg=WHITE)
        bar.pack(fill='x', padx=16, pady=13)
        tk.Label(bar, text='Live terminal & diagnostics', bg=WHITE, fg=INK,
                 font=(UI_FONT, 14, 'bold')).pack(side='left')
        self.log_combo = ttk.Combobox(bar, textvariable=self.log_filter, state='readonly', width=30)
        self.log_combo.pack(side='right', padx=(10, 0))
        self.log_combo.bind('<<ComboboxSelected>>', lambda _:self.redraw_logs())
        self._button(bar, 'Clear View', self.clear_log_view).pack(side='right', padx=5)
        self.log_text = scrolledtext.ScrolledText(outer, font=(MONO, 9), bg='#182027', fg='#dfe7e9',
                                                  insertbackground=WHITE, wrap='word', borderwidth=0,
                                                  padx=14, pady=12)
        self.log_text.pack(fill='both', expand=True, padx=16, pady=(0, 14))
        self.log_text.config(state='disabled')
        self.log_text.tag_configure('error', foreground='#ff9f9b')
        self.log_text.tag_configure('info', foreground='#a7c3ff')
        self.log_text.tag_configure('normal', foreground='#dfe7e9')

    def _build_map(self):
        outer = tk.Frame(self.maptab, bg=WHITE, highlightbackground=BORDER, highlightthickness=1)
        outer.pack(fill='both', expand=True, padx=4, pady=8)
        bar = tk.Frame(outer, bg=WHITE)
        bar.pack(fill='x', padx=16, pady=12)
        tk.Label(bar, text='Discovered architecture', bg=WHITE, fg=INK, font=(UI_FONT, 14, 'bold')).pack(side='left')
        self._button(bar, 'Export Map (JSON)', self.export_map).pack(side='right')
        self.map_text = scrolledtext.ScrolledText(outer, font=(MONO, 10), bg=WHITE, fg=INK,
                                                  wrap='word', borderwidth=0, padx=13, pady=12)
        self.map_text.pack(fill='both', expand=True, padx=16, pady=(0, 14))
        self.map_text.config(state='disabled')
        bottom = tk.Frame(self.maptab, bg=BG)
        bottom.pack(fill='x', padx=4, pady=3)
        self._button(bottom, 'Run Existing Diagnosis', lambda:self.run_maintenance('diagnose_bukuma.py')).pack(side='left', padx=5)
        self._button(bottom, 'Preview Database Repair', lambda:self.run_maintenance('repair_bukuma_columns.py')).pack(side='left', padx=5)
        self._button(bottom, 'Apply Database Repair', lambda:self.run_maintenance('repair_bukuma_columns.py', True), destructive=True).pack(side='left', padx=5)

    def populate(self):
        self.path_label.config(text=f'Project folder: {self.project.root}')
        for row in self.servicetree.get_children():
            self.servicetree.delete(row)
        for s in self.project.services:
            self.servicetree.insert('', 'end', iid=s.id,
                                   values=(s.name, 'Checking…', f'{s.host}:{s.port}' if s.port else 'Not specified',
                                           '—', ', '.join(s.dependencies) or 'None'))
        if self.selected not in self.manager.services:
            self.selected = self.project.services[-1].id if self.project.services else None
        if self.selected:
            self.servicetree.selection_set(self.selected)
            self._update_detail()
        self.log_combo['values'] = ['All services', 'panel', 'task'] + [s.id for s in self.project.services]
        self.log_filter.set('All services')
        self._write_system_map()
        self.manual_refresh()
        self.check_dependencies()

    def _selected_service(self, _event):
        sel = self.servicetree.selection()
        if sel:
            self.selected = sel[0]
            self._update_detail()

    def _update_detail(self):
        if not self.selected or self.selected not in self.manager.services:
            return
        s = self.manager.services[self.selected]
        status = self.manager.statuses.get(s.id, Status('Checking'))
        self.detail_name.config(text=f'{s.name}   ·   {status.state}')
        src = s.source
        description = (f'Source: {src}\nWorking folder: {s.cwd}\n'
                       f'Port: {s.host}:{s.port or "not determined"}  |  '
                       f'PID: {status.pid or "—"}  |  Dependencies: {", ".join(s.dependencies) or "none"}\n'
                       f'{s.notes}  {status.note}')
        self.detail_text.config(text=description)
        self.start_button.config(state=('normal' if s.command else 'disabled'))
        self.stop_button.config(state=('normal' if s.id in self.manager.owned_running() else 'disabled'))
        self.restart_button.config(state=('normal' if s.command else 'disabled'))

    def command_service(self, operation: str, ident: str | None = None):
        if not self.project.services:
            return
        if operation == 'stop' and ident is None:
            if not messagebox.askyesno('Stop managed services', 'Stop all services started by this control panel? External XAMPP/MySQL processes will remain running.'):
                return
        if operation == 'restart' and ident is None:
            if not messagebox.askyesno('Restart services', 'Restart all services owned by this control panel? External services will not be terminated.'):
                return
        self.manager.async_action(operation, ident)

    def _monitor(self, generation: int):
        while self._monitor_alive and generation == self._monitor_generation:
            snapshot = {}
            for service in list(self.project.services):
                snapshot[service.id] = self.manager.status(service)
            self.events.put(('snapshot', snapshot))
            for _ in range(16):
                if not self._monitor_alive or generation != self._monitor_generation:
                    break
                time.sleep(.2)

    def _tail_logs(self, generation: int):
        # Log files are read-only: do not alter the website's log rotation.
        while self._monitor_alive and generation == self._monitor_generation:
            monitored = []
            flask = next((s for s in self.project.services if s.kind == 'flask'), None)
            if flask:
                monitored.append((flask.id, flask.cwd / 'instance' / 'bukuma_server_errors.log'))
            cfg, _ = load_configuration(self.project.root)
            folder = Path(cfg.get('XAMPP_DIR', 'C:/xampp')) / 'mysql' / 'data'
            if folder.is_dir():
                for file in sorted(folder.glob('*.err'))[:3]:
                    monitored.append(('database', file))
                if (folder / 'mysql_error.log').is_file():
                    monitored.append(('database', folder / 'mysql_error.log'))
            for ident, file in monitored:
                try:
                    size = file.stat().st_size
                    # Do not dump an old multi-MB error log on initial scan.
                    previous = self._file_offsets.get(str(file), max(0, size - 5000))
                    if size < previous:
                        previous = 0
                    with file.open('rb') as stream:
                        stream.seek(previous)
                        data = stream.read(12000)
                        next_offset = stream.tell()
                    self._file_offsets[str(file)] = next_offset
                    if data:
                        for line in data.decode('utf-8', errors='replace').splitlines()[-90:]:
                            self.events.put(('log', ident, '[file: ' + file.name + '] ' + line))
                except (OSError, ValueError):
                    pass
            for _ in range(12):
                if not self._monitor_alive or generation != self._monitor_generation:
                    break
                time.sleep(.25)

    def manual_refresh(self):
        def job():
            statuses = {service.id: self.manager.status(service) for service in self.project.services}
            self.events.put(('snapshot', statuses))
        threading.Thread(target=job, daemon=True).start()

    def drain(self):
        if self._closed:
            return
        for _ in range(120):
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                break
            name = event[0]
            if name == 'log':
                stamp = datetime.now().strftime('%H:%M:%S')
                ident, msg = event[1], event[2]
                self.logs.append((ident, f'[{stamp}] [{ident}] {msg}\n'))
                if len(self.logs) > 6000:
                    self.logs = self.logs[-5500:]
                if self.log_filter.get() in ('All services', ident):
                    self._append_log(ident, self.logs[-1][1])
            elif name == 'snapshot':
                self._render_statuses(event[1])
            elif name == 'dependency_rows':
                self._refreshing_dependencies = False
                for row in self.deptree.get_children():
                    self.deptree.delete(row)
                for row in event[1]:
                    self.deptree.insert('', 'end', values=row)
            elif name == 'action_done':
                if event[1] == 'close':
                    self._stopping_for_exit = False
                    if self.manager.owned_running() or self.manager.auxiliary_running():
                        messagebox.showerror('Still running', 'One or more managed processes could not stop safely. The control panel will remain open. Check Live Logs and stop them before exiting.')
                    else:
                        self._shutdown()
            elif name == 'refresh':
                self.manual_refresh()
        self.after(130, self.drain)

    def _render_statuses(self, statuses: dict[str, Status]):
        self.manager.statuses = statuses
        counts = {'Running': 0, 'External': 0}
        for ident, status in statuses.items():
            counts[status.state] = counts.get(status.state, 0) + 1
            if self.servicetree.exists(ident):
                s = self.manager.services[ident]
                tag = 'ok' if status.state in ('Running', 'External') else ('warn' if status.state in ('Starting', 'Degraded', 'Unavailable', 'Starting / stopping') else 'bad')
                self.servicetree.item(ident, values=(s.name, status.state, f'{s.host}:{s.port}' if s.port else 'Not specified', status.pid or '—', ', '.join(s.dependencies) or 'None'), tags=(tag,))
        count = len(statuses)
        healthy = sum(1 for status in statuses.values() if status.state in ('Running', 'External'))
        self.summary_label.config(text=f'{healthy}/{count} reachable services')
        self._update_detail()

    def _append_log(self, ident: str, text: str):
        self.log_text.config(state='normal')
        tag = 'error' if any(word in text.lower() for word in ('error', 'failed', 'traceback', 'blocked', 'missing', 'unavailable')) else ('info' if ident == 'panel' else 'normal')
        self.log_text.insert('end', text, (tag,))
        if int(self.log_text.index('end-1c').split('.')[0]) > 4000:
            self.log_text.delete('1.0', '150.0')
        self.log_text.see('end')
        self.log_text.config(state='disabled')

    def clear_log_view(self):
        self.logs = []
        self.log_text.config(state='normal')
        self.log_text.delete('1.0', 'end')
        self.log_text.config(state='disabled')

    def redraw_logs(self):
        choice = self.log_filter.get()
        self.log_text.config(state='normal')
        self.log_text.delete('1.0', 'end')
        self.log_text.config(state='disabled')
        for name, line in self.logs[-1500:]:
            if choice in ('All services', name):
                self._append_log(name, line)

    def show_selected_logs(self):
        self.log_filter.set(self.selected or 'All services')
        self.tabs.select(self.logtab)
        self.redraw_logs()

    def _write_system_map(self):
        text = ['BUKUMA PROJECT MAP  (READ-ONLY DISCOVERY)', '=' * 58,
                f'Root: {self.project.root}', f'Found {len(self.project.services)} service(s).', '', 'SERVICES AND DEPENDENCIES', '-' * 40]
        for s in self.project.services:
            text.extend([f'• {s.name} [{s.kind}]', f'  Source: {s.source}',
                         f'  Command: {" ".join([Path(s.command[0]).name, *s.command[1:]]) if s.command else "Not auto-startable: external service or missing executable"}',
                         f'  Local endpoint: {s.host}:{s.port or "unknown"}',
                         f'  Depends on: {", ".join(s.dependencies) or "none"}', ''])
        text.extend(['DISCOVERED PROJECT COMPONENTS', '-' * 40, *self.project.components, '',
                     'CONFIG FILES', '-' * 40, *(self.project.config_sources or ['No recognized config files']), '',
                     'DISCOVERY WARNINGS', '-' * 40, *(self.project.warnings or ['None']), '',
                     'FILES INSPECTED FOR SERVICE CONFIGURATION', '-' * 40, *(self.project.discovered_files or ['None'])])
        self.map_text.config(state='normal')
        self.map_text.delete('1.0', 'end')
        self.map_text.insert('1.0', '\n'.join(text))
        self.map_text.config(state='disabled')

    def export_map(self):
        output = filedialog.asksaveasfilename(title='Export safe system map', defaultextension='.json',
                                              filetypes=[('JSON map', '*.json')], initialfile='bukuma_system_map.json')
        if not output:
            return
        target = Path(output)
        if target.exists() and not messagebox.askyesno('Confirm replacement', 'The selected file already exists. Replace it?'):
            return
        info = {'root': str(self.project.root),
                'services': [safe_service_view(s) for s in self.project.services],
                'components': self.project.components, 'warnings': self.project.warnings,
                'configuration_files': self.project.config_sources,
                'inspected_files': self.project.discovered_files}
        try:
            target.write_text(json.dumps(info, indent=2, ensure_ascii=False), encoding='utf-8')
            messagebox.showinfo('System map', f'Saved without credentials:\n{target}')
        except OSError as exc:
            messagebox.showerror('Export failed', str(exc))

    def check_dependencies(self):
        if self._refreshing_dependencies:
            return
        self._refreshing_dependencies = True
        def probe():
            rows = []
            for service in self.project.services:
                if service.kind == 'flask':
                    data = check_python_requirements(service)
                elif service.kind == 'node':
                    data = check_node_requirements(service)
                else:
                    data = []
                rows.extend([(service.name, *entry) for entry in data])
            self.events.put(('dependency_rows', rows))
        threading.Thread(target=probe, daemon=True).start()

    def selected_or_first(self, kind: str):
        item = self.manager.services.get(self.selected or '')
        if item and item.kind == kind:
            return item
        return next((s for s in self.project.services if s.kind == kind), None)

    def create_venv(self):
        s = self.selected_or_first('flask')
        if not s:
            messagebox.showwarning('No Python application', 'No Flask application was discovered.')
            return
        if (s.cwd / '.venv').exists():
            messagebox.showinfo('Already exists', '.venv already exists. No files were overwritten.')
            return
        if not messagebox.askyesno('Create venv', f'Create a new .venv in:\n{s.cwd}\n\nThis will not install packages automatically.'):
            return
        self.manager.run_maintenance(f'Create venv: {s.name}', [sys.executable, '-m', 'venv', str(s.cwd / '.venv')], s.cwd)
        self.tabs.select(self.logtab)
        self.log_filter.set('All services')

    def install_python(self):
        s = self.selected_or_first('flask')
        if not s or not s.requirements:
            messagebox.showwarning('No requirements', 'No Python requirements.txt found for a discovered Flask service.')
            return
        installed_python = select_python(s.cwd)
        if not messagebox.askyesno('Install requested Python packages', f'Run pip against:\n{installed_python}\n\nFrom:\n{s.requirements}\n\nThis downloads/changes packages only in that interpreter. Continue?'):
            return
        self.manager.run_maintenance('Install Python requirements', [installed_python, '-m', 'pip', 'install', '-r', str(s.requirements)], s.cwd)
        self.tabs.select(self.logtab)

    def install_node(self):
        s = self.selected_or_first('node')
        if not s:
            messagebox.showwarning('No Node application', 'No Node application was discovered.')
            return
        npm = shutil.which('npm.cmd' if os.name == 'nt' else 'npm')
        if not npm:
            messagebox.showerror('npm missing', 'Install Node.js/npm first. No changes were made.')
            return
        lockfile = s.cwd / 'package-lock.json'
        args = [npm, 'ci' if lockfile.exists() else 'install']
        if not messagebox.askyesno('Install Node dependencies', f'Run {" ".join(Path(x).name for x in args)} in:\n{s.cwd}\n\nThis changes node_modules. Continue?'):
            return
        self.manager.run_maintenance('Install Node dependencies', args, s.cwd)
        self.tabs.select(self.logtab)

    def run_maintenance(self, filename: str, apply: bool = False):
        file = self.project.root / filename
        if not file.is_file():
            messagebox.showinfo('Not available', f'{filename} was not found in the selected project root. Nothing was changed.')
            return
        if apply:
            if not messagebox.askyesno('Database backup required', 'WARNING: This operation changes your database schema.\n\nBack up bukuma_cacao using phpMyAdmin BEFORE continuing.\n\nHave you completed your backup and do you want to apply the additive migration?'):
                return
        s = self.selected_or_first('flask')
        python = select_python(s.cwd) if s else sys.executable
        cfg, _ = load_configuration(self.project.root)
        self.manager.run_maintenance(f'{filename} {"--apply" if apply else "--check"}',
                                     [python, '-u', str(file)] + (['--apply'] if apply else []), self.project.root, cfg)
        self.tabs.select(self.logtab)

    def open_website(self):
        s = self.selected_or_first('flask')
        if not s or not s.port:
            messagebox.showwarning('No website', 'No configured Flask endpoint was discovered.')
            return
        host = '127.0.0.1' if s.host in ('0.0.0.0', '::') else s.host
        webbrowser.open(f'http://{host}:{s.port}/')

    def open_xampp(self):
        cfg, _ = load_configuration(self.project.root)
        _, _, _, control = mysql_paths(cfg)
        if not control:
            messagebox.showwarning('XAMPP not found', 'xampp-control.exe was not found at the verified XAMPP locations. Open XAMPP manually or set XAMPP_DIR in your existing db_config.bat.')
            return
        try:
            if os.name == 'nt':
                os.startfile(str(control))
            else:
                messagebox.showinfo('Windows only', 'XAMPP Control Panel is a Windows executable.')
        except OSError as exc:
            messagebox.showerror('Unable to open XAMPP', str(exc))

    def choose_project(self):
        if self.manager.owned_running() or self.manager.has_activity():
            messagebox.showwarning('Stop managed services', 'Stop all managed services before selecting a different project.')
            return
        path = filedialog.askdirectory(title='Select the website project root', initialdir=str(self.project.root))
        if not path:
            return
        try:
            new_project = discover_project(Path(path))
        except (OSError, ValueError) as exc:
            messagebox.showerror('Invalid project folder', str(exc))
            return
        self._monitor_generation += 1
        self._monitor_alive = False
        self.project = new_project
        self.manager = ServiceManager(new_project.services, self.events)
        self.selected = None
        self._monitor_alive = True
        self._file_offsets = {}
        threading.Thread(target=self._monitor, args=(self._monitor_generation,), daemon=True).start()
        threading.Thread(target=self._tail_logs, args=(self._monitor_generation,), daemon=True).start()
        self.populate()
        self.manager.log('panel', f'Project scanned: {new_project.root}')

    def close_panel(self):
        if self._stopping_for_exit:
            return
        if self.manager.has_activity():
            messagebox.showwarning('Operation still running', 'An install or maintenance task is still running. Finish it before exiting to avoid abandoning the process.')
            return
        running = self.manager.owned_running()
        if not running:
            self._shutdown()
            return
        if not messagebox.askyesno('Stop services before exiting', 'This panel owns running processes. Stop all managed services before closing?\n\nIf MySQL cannot stop gracefully, the panel will remain open rather than force-killing it.'):
            return
        self._stopping_for_exit = True
        self.manager.async_action('stop', None, on_done='close')

    def _shutdown(self):
        self._closed = True
        self._monitor_alive = False
        self.destroy()
