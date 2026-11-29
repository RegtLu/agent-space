"""Restore normal script-local imports in this isolated embedded distribution
and prevent background console-window flashing on Windows GUI/pythonw hosts.

The embedded runtime keeps its explicit standard library/site-packages search
path and ignores PYTHONPATH. Only a real entry script's own directory is added,
matching ordinary CPython script invocation; -c/-m never add the working dir.
"""
import os,sys
if sys.argv and sys.argv[0] not in ('','-c','-m'):
    _entry=os.path.abspath(sys.argv[0])
    if os.path.isfile(_entry):sys.path.insert(0,os.path.dirname(_entry))

if sys.platform == 'win32' and os.environ.get('ANET_ALLOW_CONSOLE') != '1':
    try:
        import ctypes, subprocess
        _no_console = (
            os.path.basename(sys.executable).lower() == 'pythonw.exe'
            or ctypes.windll.kernel32.GetConsoleWindow() == 0
        )
        if _no_console:
            _orig_popen_init = subprocess.Popen.__init__
            _CREATE_NO_WINDOW = 0x08000000
            _EXPLICIT_CONSOLE = 0x00000010 | 0x00000008  # CREATE_NEW_CONSOLE | DETACHED_PROCESS
            def _hidden_popen_init(self, *args, **kwargs):
                flags = int(kwargs.get('creationflags') or 0)
                if not (flags & _EXPLICIT_CONSOLE):
                    kwargs['creationflags'] = flags | _CREATE_NO_WINDOW
                    si = kwargs.get('startupinfo')
                    if si is None:
                        si = subprocess.STARTUPINFO()
                        kwargs['startupinfo'] = si
                    si.dwFlags |= getattr(subprocess, 'STARTF_USESHOWWINDOW', 0x00000001)
                    si.wShowWindow = getattr(subprocess, 'SW_HIDE', 0)
                return _orig_popen_init(self, *args, **kwargs)
            subprocess.Popen.__init__ = _hidden_popen_init
    except Exception:
        pass
