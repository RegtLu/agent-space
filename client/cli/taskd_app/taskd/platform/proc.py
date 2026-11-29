"""Running child processes: output spooled to private files, the whole tree killed on timeout or
cancellation, nothing the task wrote ever placed on a command line."""
from __future__ import annotations

import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit
from ..activity import emit

MAX_OUTPUT = 8 * 1024 * 1024
_PROXY_KEYS = ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'WS_PROXY', 'WSS_PROXY',
               'http_proxy', 'https_proxy', 'all_proxy', 'ws_proxy', 'wss_proxy')


def _tcp_alive(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.12):
            return True
    except OSError:
        return False


def _win_effective_env(env: dict | None) -> dict | None:
    """Self-heal stale localhost proxy env on Windows and inherit live WinINet system proxy."""
    if sys.platform != 'win32':
        return env
    merged = dict(os.environ if env is None else env)
    changed = False
    cur = merged.get('HTTPS_PROXY') or merged.get('https_proxy') or merged.get('HTTP_PROXY') or merged.get('http_proxy') or ''
    if cur:
        try:
            u = urlsplit(cur if '://' in cur else 'http://' + cur)
            if u.hostname in ('127.0.0.1', 'localhost') and u.port and not _tcp_alive(u.hostname, u.port):
                for k in _PROXY_KEYS:
                    merged.pop(k, None)
                cur = ''
                changed = True
        except ValueError:
            pass
    if not cur:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\CurrentVersion\Internet Settings') as k:
                enabled = int(winreg.QueryValueEx(k, 'ProxyEnable')[0] or 0)
                raw_srv = str(winreg.QueryValueEx(k, 'ProxyServer')[0] or '').strip()
            if enabled == 1 and raw_srv:
                chosen = ''
                if '=' in raw_srv:
                    parts = dict(p.split('=', 1) for p in raw_srv.split(';') if '=' in p)
                    chosen = parts.get('https') or parts.get('http') or next(iter(parts.values()), '')
                else:
                    chosen = raw_srv.split(';')[0].strip()
                if chosen:
                    proxy_url = chosen if '://' in chosen else 'http://' + chosen
                    u = urlsplit(proxy_url)
                    if not (u.hostname in ('127.0.0.1', 'localhost') and u.port) or _tcp_alive(u.hostname, u.port):
                        merged['HTTP_PROXY'] = proxy_url
                        merged['HTTPS_PROXY'] = proxy_url
                        merged['ALL_PROXY'] = proxy_url
                        no_proxy = merged.get('NO_PROXY') or merged.get('no_proxy') or ''
                        items = [x.strip() for x in no_proxy.split(',') if x.strip()]
                        for local_h in ('127.0.0.1', 'localhost'):
                            if local_h not in items:
                                items.append(local_h)
                        merged['NO_PROXY'] = ','.join(items)
                        changed = True
        except OSError:
            pass
    return merged if (changed or env is not None) else None


def background_options(*, new_group=False):
    """Console children of pythonw need this on every launch, even with redirected stdio.

    Do not combine CREATE_NO_WINDOW with DETACHED_PROCESS: Windows ignores it then.
    Interactive commands (for example login) deliberately do not use this helper.
    """
    if sys.platform != 'win32':
        return {}
    opts = {'creationflags': 0x08000000 | (0x00000200 if new_group else 0)}
    if hasattr(subprocess, 'STARTUPINFO'):
        si = subprocess.STARTUPINFO()
        si.dwFlags |= getattr(subprocess, 'STARTF_USESHOWWINDOW', 0x00000001)
        si.wShowWindow = getattr(subprocess, 'SW_HIDE', 0)
        opts['startupinfo'] = si
    return opts


class ProcResult:
    def __init__(self, code, stdout, stderr, timed_out=False, canceled=False, duration=0.0):
        self.code, self.stdout, self.stderr = code, stdout, stderr
        self.timed_out, self.canceled, self.duration = timed_out, canceled, duration

    @property
    def ok(self):
        return self.code == 0 and not self.timed_out and not self.canceled


def windows_script_argv(argv):
    """npm installs .cmd launchers on Windows, which CreateProcess cannot start directly."""
    if sys.platform == 'win32' and Path(argv[0]).suffix.lower() in ('.cmd', '.bat'):
        return [os.environ.get('COMSPEC', 'cmd.exe'), '/d', '/s', '/c', subprocess.list2cmdline(argv)]
    return argv


def kill_tree(proc):
    if proc.poll() is not None:
        return
    if sys.platform == 'win32':
        subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'], capture_output=True, **background_options())
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


def run(argv, *, stdin_text='', cwd=None, env=None, timeout=None, cancel=None, max_output=MAX_OUTPUT,
        on_stdout_line=None, done_when=None, done_grace=0.8):
    """Run argv to completion; stdin_text is written to its standard input."""
    argv = windows_script_argv([str(a) for a in argv])
    kwargs = {}
    if sys.platform == 'win32':
        kwargs.update(background_options(new_group=True))
        env = _win_effective_env(env)
    else:
        kwargs['start_new_session'] = True
    start = time.monotonic()
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=out, stderr=err, **kwargs)
        timed_out = canceled = reaped_after_done = False
        done_since = None
        output_size = 0
        read_pos = 0
        line_buf = b''
        def _pump_stdout():
            nonlocal read_pos, line_buf
            if on_stdout_line is None:
                return
            out_size = os.fstat(out.fileno()).st_size
            if out_size <= read_pos:
                return
            chunk = os.pread(out.fileno(), min(65536, out_size - read_pos), read_pos) if hasattr(os, 'pread') else b''
            if not chunk:
                pos = out.tell()
                out.seek(read_pos)
                chunk = out.read(min(65536, out_size - read_pos))
                out.seek(pos)
            if not chunk:
                return
            read_pos += len(chunk)
            line_buf += chunk
            while b'\n' in line_buf:
                raw_line, line_buf = line_buf.split(b'\n', 1)
                try:
                    on_stdout_line(raw_line.decode('utf-8', errors='replace').strip())
                except Exception:
                    pass
        try:
            proc.stdin.write(stdin_text.encode('utf-8'))
            proc.stdin.close()
        except (BrokenPipeError, OSError):
            pass
        while proc.poll() is None:
            size = os.fstat(out.fileno()).st_size + os.fstat(err.fileno()).st_size
            if size > output_size:
                emit('executor_output')
                output_size = size
                _pump_stdout()
            if done_when is not None:
                try:
                    is_done = bool(done_when())
                except Exception:
                    is_done = False
                if is_done:
                    if done_since is None:
                        done_since = time.monotonic()
                    elif time.monotonic() - done_since >= done_grace:
                        reaped_after_done = True
                        kill_tree(proc)
                        break
            if timeout is not None and time.monotonic() - start > timeout:
                timed_out = True
                kill_tree(proc)
                break
            if cancel is not None and cancel.is_set():
                canceled = True
                kill_tree(proc)
                break
            time.sleep(0.12)
        proc.wait()
        _pump_stdout()
        if on_stdout_line is not None and line_buf.strip():
            try:
                on_stdout_line(line_buf.decode('utf-8', errors='replace').strip())
            except Exception:
                pass
        out.seek(0)
        err.seek(0)
        stdout = out.read(max_output).decode('utf-8', errors='replace')
        stderr = err.read(64 * 1024).decode('utf-8', errors='replace')
    rc = 0 if reaped_after_done else proc.returncode
    return ProcResult(rc, stdout, stderr, timed_out, canceled, time.monotonic() - start)


def start_detached(argv, log_path=None):
    """Start a process that outlives this one, with no console window on Windows."""
    out = open(log_path, 'a') if log_path else subprocess.DEVNULL
    kwargs = {'stdin': subprocess.DEVNULL, 'stdout': out, 'stderr': out, 'close_fds': True}
    if sys.platform == 'win32':
        kwargs.update(background_options(new_group=True))
        eff_env = _win_effective_env(None)
        if eff_env is not None:
            kwargs['env'] = eff_env
    else:
        kwargs['start_new_session'] = True
    return subprocess.Popen([str(a) for a in argv], **kwargs)
