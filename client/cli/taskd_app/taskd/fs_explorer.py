"""Filesystem directory explorer and local Codex session discovery for owner chat."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import string
import time
import urllib.request

SESSION_UUID_RE = re.compile(r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$')
SAFE_SESSION_ID_RE = re.compile(r'^[A-Za-z0-9_-]{8,64}$')

SKIP_DIR_NAMES = frozenset({
    'node_modules', '__pycache__', '.git', '.hg', '.svn', '.venv', 'venv', 'env',
    'dist', 'build', 'target', 'out', '.next', '.nuxt', '.idea', '.vscode',
    '.pytest_cache', '.mypy_cache', '.ruff_cache', '.tox', 'coverage',
    '$RECYCLE.BIN', 'System Volume Information', 'Recovery', 'PerfLogs',
})

PROJECT_MARKERS = (
    '.git', 'pyproject.toml', 'package.json', 'Cargo.toml', 'go.mod',
    'CMakeLists.txt', 'Makefile', 'AGENTS.md', 'CLAUDE.md', 'pom.xml',
)

_OWNER_PEER_CACHE: dict[tuple[str, str], tuple[float, bool]] = {}


def canon_cmp_path(raw: str | Path | None) -> str:
    if not raw:
        return ''
    s = str(raw).strip()
    if not s:
        return ''
    try:
        p = Path(s).expanduser()
        if p.exists():
            s = str(p.resolve())
    except OSError:
        pass
    s = s.replace('\\', '/')
    if len(s) > 1 and not re.fullmatch(r'[A-Za-z]:/', s):
        s = s.rstrip('/')
    if os.name == 'nt' or re.match(r'^[A-Za-z]:/', s):
        s = s.lower()
    return s


def _build_breadcrumbs(resolved_path: Path) -> list[dict]:
    parts = resolved_path.parts
    if not parts:
        return [{'name': str(resolved_path), 'path': str(resolved_path)}]
    crumbs = []
    cur = Path(parts[0])
    root_label = parts[0].rstrip('\\/') or parts[0]
    crumbs.append({'name': root_label, 'path': str(cur)})
    for seg in parts[1:]:
        cur = cur / seg
        crumbs.append({'name': seg, 'path': str(cur)})
    return crumbs


def _is_project_dir(dir_path: Path) -> bool:
    for marker in PROJECT_MARKERS:
        try:
            if (dir_path / marker).exists():
                return True
        except OSError:
            return False
    return False


def _candidate_codex_homes(codex_homes=None) -> list[Path]:
    raw_list = list(codex_homes or [])
    env_home = os.environ.get('CODEX_HOME')
    if env_home:
        raw_list.append(env_home)
    raw_list.append(Path.home() / '.codex')
    seen = set()
    out = []
    for item in raw_list:
        if not item:
            continue
        try:
            p = Path(item).expanduser().resolve()
        except OSError:
            continue
        key = str(p)
        if key not in seen and p.is_dir():
            seen.add(key)
            out.append(p)
    return out


def _clean_session_title(raw: str) -> str:
    if not isinstance(raw, str):
        return ''
    text = raw.strip()
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith(('# AGENTS.md', '<environment_context>', '<permissions', '<collaboration_mode>', '准则：', '身份：')):
            continue
        s = re.sub(r'^\[用户\]\s*', '', s)
        s = re.sub(r'[`*_#>]+', ' ', s)
        s = re.sub(r'\s+', ' ', s).strip()
        if len(s) >= 2:
            return (s[:44] + '…') if len(s) > 45 else s
    return ''


def _extract_fallback_title(jsonl_path: Path) -> str:
    try:
        with jsonl_path.open('r', encoding='utf-8', errors='replace') as fh:
            for idx, line in enumerate(fh):
                if idx == 0:
                    continue
                if idx > 40:
                    break
                if '"user"' not in line and '"user_message"' not in line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                rtype = row.get('type')
                payload = row.get('payload') or {}
                if rtype == 'event_msg' and payload.get('type') == 'user_message':
                    t = _clean_session_title(payload.get('message') or '')
                    if t:
                        return t
                if rtype == 'response_item' and payload.get('role') == 'user':
                    for block in (payload.get('content') or []):
                        if isinstance(block, dict) and isinstance(block.get('text'), str):
                            txt = block['text']
                            if '用户最新消息：\n' in txt:
                                txt = txt.split('用户最新消息：\n', 1)[1]
                            if txt.lstrip().startswith(('# AGENTS.md', '<environment_context>', '<permissions')):
                                continue
                            t = _clean_session_title(txt)
                            if t:
                                return t
    except OSError:
        pass
    return ''


def list_dir_sessions(dir_path: str | Path, *, codex_homes=None, limit: int = 10) -> list[dict]:
    """Return recent local Codex sessions recorded for `dir_path`."""
    target_cmp = canon_cmp_path(dir_path)
    if not target_cmp:
        return []
    homes = _candidate_codex_homes(codex_homes)
    if not homes:
        return []

    index_map: dict[str, dict] = {}
    rollout_files: list[tuple[float, Path]] = []
    for home in homes:
        idx_file = home / 'session_index.jsonl'
        if idx_file.is_file():
            try:
                with idx_file.open('r', encoding='utf-8', errors='replace') as fh:
                    for line in fh:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            obj = json.loads(line)
                        except ValueError:
                            continue
                        sid = obj.get('id')
                        if isinstance(sid, str) and sid:
                            index_map[sid] = {
                                'title': str(obj.get('thread_name') or '').strip(),
                                'updated_at': str(obj.get('updated_at') or '').strip(),
                            }
            except OSError:
                pass
        sess_root = home / 'sessions'
        if sess_root.is_dir():
            try:
                for p in sess_root.rglob('*.jsonl'):
                    try:
                        st = p.stat()
                    except OSError:
                        continue
                    if st.st_size > 0:
                        rollout_files.append((st.st_mtime, p))
            except OSError:
                pass

    rollout_files.sort(key=lambda item: item[0], reverse=True)
    results: list[dict] = []
    seen_ids: set[str] = set()
    for mtime, fpath in rollout_files[:260]:
        try:
            with fpath.open('r', encoding='utf-8', errors='replace') as fh:
                first_line = fh.readline()
        except OSError:
            continue
        if not first_line:
            continue
        try:
            meta_row = json.loads(first_line)
        except ValueError:
            continue
        if meta_row.get('type') != 'session_meta':
            continue
        payload = meta_row.get('payload') or {}
        sid = str(payload.get('id') or payload.get('session_id') or '').strip()
        if not sid or sid in seen_ids or not SAFE_SESSION_ID_RE.fullmatch(sid):
            continue
        sess_cwd = payload.get('cwd')
        if canon_cmp_path(sess_cwd) != target_cmp:
            continue
        seen_ids.add(sid)
        idx_info = index_map.get(sid) or {}
        title = _clean_session_title(idx_info.get('title') or '') or _extract_fallback_title(fpath) or f'会话 {sid[:8]}'
        updated_iso = idx_info.get('updated_at') or str(payload.get('timestamp') or '')
        results.append({
            'id': sid,
            'harness': 'codex',
            'title': title[:60],
            'updated_at': updated_iso[:40],
            'updated_ts': int(mtime),
        })
        if len(results) >= limit:
            break
    return results


def resolve_codex_resume_session(session_id: str, *, codex_homes=None, target_codex_home: str | Path | None = None) -> dict | None:
    """Verify `session_id` exists in local Codex sessions and stage into `target_codex_home` if needed."""
    if not isinstance(session_id, str):
        return None
    sid = session_id.strip()
    if not (SESSION_UUID_RE.fullmatch(sid) or SAFE_SESSION_ID_RE.fullmatch(sid)):
        return None
    homes = _candidate_codex_homes(codex_homes)
    for home in homes:
        sess_root = home / 'sessions'
        if not sess_root.is_dir():
            continue
        try:
            matches = list(sess_root.rglob(f'*{sid}*.jsonl'))
        except OSError:
            continue
        for fpath in matches:
            try:
                with fpath.open('r', encoding='utf-8', errors='replace') as fh:
                    first = json.loads(fh.readline() or '{}')
            except (OSError, ValueError):
                continue
            if first.get('type') != 'session_meta':
                continue
            payload = first.get('payload') or {}
            found_id = str(payload.get('id') or payload.get('session_id') or '').strip()
            if found_id != sid:
                continue
            if target_codex_home:
                try:
                    thome = Path(target_codex_home).expanduser().resolve()
                    if thome != home:
                        rel = fpath.relative_to(home)
                        dest = thome / rel
                        if not dest.exists():
                            dest.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(fpath, dest)
                except (OSError, ValueError):
                    pass
            return {
                'id': sid,
                'cwd': str(payload.get('cwd') or ''),
                'path': str(fpath),
            }
    return None


def browse_fs(
    path: str | None = None,
    *,
    default_work_dir: str | Path | None = None,
    workspaces: list[dict] | None = None,
    codex_homes=None,
) -> dict:
    """Browse directories and discover historical Codex sessions on this machine."""
    ws_list = [w for w in (workspaces or []) if isinstance(w, dict)]
    ws_by_cmp: dict[str, dict] = {}
    for w in ws_list:
        raw_p = w.get('path') or w.get('path_hint')
        if raw_p:
            ws_by_cmp[canon_cmp_path(raw_p)] = w

    fallback = None
    if default_work_dir:
        try:
            cand = Path(default_work_dir).expanduser().resolve()
            if cand.is_dir():
                fallback = cand
        except OSError:
            fallback = None
    if fallback is None:
        fallback = Path.home().resolve()

    if path and str(path).strip():
        try:
            target = Path(str(path).strip()).expanduser().resolve()
        except OSError as exc:
            raise ValueError(f'无法解析路径: {exc}') from exc
        if not target.exists() or not target.is_dir():
            raise ValueError('所选路径不存在或不是文件夹。')
    else:
        target = fallback

    roots: list[dict] = []
    seen_roots: set[str] = set()

    def _add_root(label: str, rpath: Path, kind: str = 'system'):
        try:
            rp = rpath.resolve()
            if not rp.is_dir():
                return
        except OSError:
            return
        ck = canon_cmp_path(rp)
        if ck in seen_roots:
            return
        seen_roots.add(ck)
        roots.append({'name': label[:40], 'path': str(rp), 'kind': kind})

    if fallback:
        _add_root(f'默认 ({fallback.name or str(fallback)})', fallback, 'workspace')
    _add_root('主目录', Path.home(), 'home')
    for w in ws_list:
        if w.get('auto_discovered'):
            continue
        raw_p = w.get('path') or w.get('path_hint')
        if raw_p:
            _add_root(str(w.get('name') or Path(raw_p).name), Path(raw_p), 'workspace')
    if os.name == 'nt':
        for ch in string.ascii_uppercase:
            drv = Path(f'{ch}:\\')
            try:
                if drv.exists():
                    _add_root(f'{ch}: 盘', drv, 'drive')
            except OSError:
                continue
    else:
        _add_root('根目录 /', Path('/'), 'drive')
        for common in ('/data', '/opt', '/srv'):
            p = Path(common)
            if p.is_dir():
                _add_root(common, p, 'drive')

    parent = target.parent if target.parent != target else None
    entries: list[dict] = []
    try:
        with os.scandir(target) as it:
            for de in it:
                name = de.name
                if not name or name.startswith('.') or name in SKIP_DIR_NAMES:
                    continue
                try:
                    if not de.is_dir(follow_symlinks=True):
                        continue
                    sub_path = Path(de.path).resolve()
                except OSError:
                    continue
                sub_cmp = canon_cmp_path(sub_path)
                matched_ws = ws_by_cmp.get(sub_cmp)
                is_proj = _is_project_dir(sub_path)
                item = {
                    'name': name[:80],
                    'path': str(sub_path),
                    'is_project': is_proj,
                }
                if matched_ws and matched_ws.get('id'):
                    item['workspace_id'] = matched_ws['id']
                entries.append(item)
    except PermissionError as exc:
        raise ValueError('当前系统账户无权读取此文件夹。') from exc
    except OSError as exc:
        raise ValueError(f'无法读取目录内容: {exc}') from exc

    entries.sort(key=lambda e: (not e.get('is_project'), e['name'].lower()))
    entries = entries[:150]

    cur_cmp = canon_cmp_path(target)
    cur_ws = ws_by_cmp.get(cur_cmp)
    sessions = list_dir_sessions(target, codex_homes=codex_homes, limit=10)
    return {
        'live_fs': True,
        'current_path': str(target),
        'current_name': target.name or str(target),
        'current_is_project': _is_project_dir(target),
        'current_workspace_id': cur_ws['id'] if cur_ws and cur_ws.get('id') else None,
        'parent_path': str(parent) if parent is not None else None,
        'breadcrumbs': _build_breadcrumbs(target),
        'roots': roots[:16],
        'entries': entries,
        'sessions': sessions,
    }


def is_owner_peer(data_dir: Path | None, peer_aid: str | None, accepts_peer_fn=None) -> bool:
    """Verify `peer_aid` belongs to the owner of this node (not merely a public caller)."""
    if not peer_aid or (callable(accepts_peer_fn) and not accepts_peer_fn(peer_aid)):
        return False
    if data_dir is None:
        return True
    conn_file = Path(data_dir) / 'portal' / 'connection.json'
    if not conn_file.is_file():
        return True
    try:
        conn = json.loads(conn_file.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return False
    portal_url = str(conn.get('portal') or '').rstrip('/')
    node_token = str(conn.get('node_token') or '').strip()
    if not portal_url or not node_token:
        return True
    cache_key = (portal_url, peer_aid)
    now = time.monotonic()
    cached = _OWNER_PEER_CACHE.get(cache_key)
    if cached and now - cached[0] < 60.0:
        return cached[1]
    req = urllib.request.Request(
        portal_url + '/api/node/admit',
        data=json.dumps({'caller': peer_aid}).encode('utf-8'),
        headers={
            'Content-Type': 'application/json',
            'Authorization': 'Bearer ' + node_token,
        },
        method='POST',
    )
    try:
        with urllib.request.urlopen(req, timeout=4) as resp:
            body = json.loads(resp.read().decode('utf-8') or '{}')
    except Exception:
        return False
    allowed = bool(body.get('admit')) and (body.get('is_owner_peer') is not False)
    _OWNER_PEER_CACHE[cache_key] = (now, allowed)
    return allowed
