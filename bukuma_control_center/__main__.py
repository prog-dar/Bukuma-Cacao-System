"""Run with: python -m bukuma_control_center --project PATH"""
from __future__ import annotations
import argparse
from pathlib import Path
from tkinter import filedialog, Tk
from .gui import Dashboard
from .display import enable_dpi_awareness


def main():
    enable_dpi_awareness()
    parser = argparse.ArgumentParser(description='Bukuma Control Center (Tkinter)')
    parser.add_argument('--project', type=Path, help='Directory containing the website app.py')
    args = parser.parse_args()
    candidate = args.project or Path(__file__).resolve().parents[1]
    if not (candidate / 'app.py').exists() and not (candidate / 'package.json').exists():
        chooser = Tk()
        chooser.withdraw()
        choice = filedialog.askdirectory(title='Choose your Bukuma Cacao project folder', initialdir=str(candidate))
        chooser.destroy()
        if not choice:
            return
        candidate = Path(choice)
    app = Dashboard(candidate)
    app.mainloop()

if __name__ == '__main__':
    main()
