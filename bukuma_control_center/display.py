"""Enable native Windows rendering before creating any Tk window."""
import ctypes
import os


def enable_dpi_awareness():
    if os.name != 'nt':
        return 'not-windows'
    # System awareness avoids Windows enlarging a low-resolution bitmap and is
    # supported by older bundled Tk versions. Restart after changing monitors/DPI.
    try:
        result = ctypes.windll.shcore.SetProcessDpiAwareness(1)
        if result == 0:
            return 'system-aware'
        if result & 0xffffffff == 0x80070005:
            return 'already-configured'
    except (AttributeError, OSError):
        pass
    try:
        return 'system-aware' if ctypes.windll.user32.SetProcessDPIAware() else 'unchanged'
    except (AttributeError, OSError):
        return 'unavailable'
