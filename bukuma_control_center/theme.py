"""Live control-center colors and per-user appearance preference."""
import json
import os
from pathlib import Path

DARK_COLORS = {
    '#f5f3f0': '#14191f', '#ffffff': '#1e252e', '#2d201a': '#f1f3f5',
    '#593a2b': '#283441', '#a56a44': '#425a70', '#786a63': '#b8c3ce',
    '#ded5cd': '#394653', '#157b54': '#74dfb1', '#b43b3b': '#ff9e9e',
    '#ad6a18': '#f2c578', '#e9e0d7': '#2b3541', '#eee7e0': '#303d4b',
    '#f4e6d9': '#354e65', '#faf7f3': '#242e39', '#e3d4c9': '#ced7df',
}


def color(value, option, mode):
    if mode != 'dark':
        return value
    # White label/button text stays bright; white surfaces become dark.
    if option in ('foreground', 'activeforeground', 'insertbackground'):
        if value.lower() == '#ffffff':
            return '#ffffff'
        if value.lower() == '#593a2b':
            return '#e3bc95'
    if option in ('background', 'activebackground') and value.lower() == '#b43b3b':
        return '#963e49'
    return DARK_COLORS.get(value.lower(), value)


def preference_path():
    base = Path(os.environ['LOCALAPPDATA']) if os.environ.get('LOCALAPPDATA') else Path.home()/'.config'
    return base/'BukumaControlCenter'/'appearance.json'


def load_theme(path=None):
    try:
        data=json.loads((path or preference_path()).read_text(encoding='utf-8'))
        return data['theme'] if isinstance(data,dict) and data.get('theme') in ('light','dark') else 'light'
    except (OSError, ValueError):
        return 'light'


def save_theme(mode, path=None):
    if mode not in ('light','dark'):
        raise ValueError('Unknown theme')
    path=path or preference_path()
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix('.tmp')
    temp.write_text(json.dumps({'theme':mode}),encoding='utf-8')
    os.replace(temp,path)


def recolor_widgets(root, mode):
    """Update existing widgets in place; preserve text, selection and processes."""
    options=('background','foreground','activebackground','activeforeground',
             'highlightbackground','highlightcolor','insertbackground',
             'selectbackground','selectforeground','disabledforeground',
             'troughcolor')
    def visit(widget):
        if not hasattr(widget,'_bukuma_light_colors'):
            available=widget.keys()
            widget._bukuma_light_colors={key:str(widget.cget(key)) for key in options if key in available}
        values={key:color(value,key,mode) for key,value in widget._bukuma_light_colors.items()}
        if mode=='dark':
            if 'disabledforeground' in values: values['disabledforeground']='#9ba8b5'
            if 'highlightcolor' in values: values['highlightcolor']='#8abfff'
            if 'troughcolor' in values: values['troughcolor']='#14191f'
            if 'selectbackground' in values: values['selectbackground']='#354e65'
            if 'selectforeground' in values: values['selectforeground']='#ffffff'
        if values: widget.configure(**values)
        for child in widget.winfo_children(): visit(child)
    visit(root)
