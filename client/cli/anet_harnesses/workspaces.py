"""Multi-project Workspace Registry with optional child-folder discovery and hot reload.

Stores user-registered project directories in `<node>/client/workspaces.json` while
staying backward-compatible with `<node>/client/settings.json['workspace']` and
`<node>/taskd/config.json['work_dir']`. Changing or adding workspaces takes effect
immediately on the next chat turn without mutating sealed `taskd` self-test state.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import time
import uuid

from .client_config import ensure_directory
from .network import new_private_fd
from .workbuddy_mcp import Conflict, native_replace, parse, read_bytes

SCHEMA = 'anet-workspaces/1'
MAX_ITEMS = 24
MAX_DISCOVERED_TOTAL = 32
MAX_CHILDREN_PER_PARENT = 16
SKIP_CHILD_NAMES = frozenset({
    '.git', '.hg', '.svn', '.idea', '.vscode', '__pycache__', 'node_modules',
    '.venv', 'venv', 'env', 'dist', 'build', 'target', 'out', '.next', '.nuxt',
    'taskd-work', 'taskd-inputs', '.anet_out', 'System Volume Information', '$RECYCLE.BIN',
})
PROJECT_MARKERS = (
    '.git', 'pyproject.toml', 'package.json', 'Cargo.toml', 'go.mod',
    'pom.xml', 'CMakeLists.txt', 'Makefile', 'README.md',
)


def _ws_id_for_path(path_str: str, prefix: str = 'ws_') -> str:
    norm = os.path.normcase(os.path.normpath(path_str))
    return prefix + hashlib.sha256(norm.encode('utf-8', errors='replace')).hexdigest()[:10]


def _is_project_dir(folder: Path) -> bool:
    try:
        for m in PROJECT_MARKERS:
            if (folder / m).exists():
                return True
        for child in folder.iterdir():
            if child.suffix.lower() in ('.sln', '.csproj', '.xcodeproj'):
                return True
    except OSError:
        pass
    return False


class WorkspaceRegistry:
    def __init__(self, context: dict | None = None):
        ctx = context or {}
        self.home = Path(ctx.get('config_home') or Path.home()).expanduser()
        self.node = Path(ctx.get('anet_root') or os.environ.get('ANET_DATA_DIR') or (self.home / '.anet')).expanduser()
        self.path = self.node / 'client/workspaces.json'
        self.settings_path = self.node / 'client/settings.json'
        self.taskd_cfg_path = self.node / 'taskd/config.json'

    def _legacy_default_path(self) -> Path:
        settings = parse(read_bytes(self.settings_path))
        cand = settings.get('workspace') if isinstance(settings, dict) else None
        if not cand:
            tcfg = parse(read_bytes(self.taskd_cfg_path))
            cand = tcfg.get('work_dir') if isinstance(tcfg, dict) else None
        if isinstance(cand, str) and cand.strip():
            return Path(cand.strip()).expanduser()
        return self.home / 'ANet'

    def _validate_folder(self, raw_path: str | Path, *, allow_create_default: bool = False) -> Path:
        p = Path(raw_path).expanduser()
        default_anet = (self.home / 'ANet')
        if allow_create_default and not p.exists():
            try:
                if os.path.normcase(str(p.absolute())) == os.path.normcase(str(default_anet.absolute())):
                    p.mkdir(parents=True, exist_ok=True)
            except OSError:
                pass
        try:
            resolved = p.resolve()
        except OSError:
            raise Conflict('workspace_must_be_existing_folder') from None
        if not resolved.is_dir():
            raise Conflict('workspace_must_be_existing_folder')
        try:
            node_resolved = self.node.resolve()
            if resolved == node_resolved or resolved.is_relative_to(node_resolved):
                raise Conflict('workspace_inside_data_dir')
        except OSError:
            pass
        if not os.access(resolved, os.W_OK):
            raise Conflict('workspace_not_writable')
        return resolved

    def _load_raw(self) -> dict:
        doc = parse(read_bytes(self.path))
        items = doc.get('items') if isinstance(doc, dict) and isinstance(doc.get('items'), list) else []
        cleaned = []
        seen_ids = set()
        for raw in items[:MAX_ITEMS]:
            if not isinstance(raw, dict):
                continue
            p_str = str(raw.get('path') or '').strip()
            if not p_str:
                continue
            wid = str(raw.get('id') or '').strip() or _ws_id_for_path(p_str)
            if wid in seen_ids:
                continue
            seen_ids.add(wid)
            name = str(raw.get('name') or Path(p_str).name or '工作目录').strip()[:48]
            cleaned.append({
                'id': wid,
                'name': name,
                'path': p_str,
                'auto_children': bool(raw.get('auto_children')),
            })
        legacy = self._legacy_default_path()
        legacy_str = str(legacy)
        legacy_norm = os.path.normcase(os.path.normpath(legacy_str))
        matched_legacy = next(
            (it for it in cleaned if os.path.normcase(os.path.normpath(it['path'])) == legacy_norm),
            None,
        )
        if not cleaned:
            wid = _ws_id_for_path(legacy_str)
            lbl = '默认工作区 (ANet)' if legacy.name == 'ANet' else (legacy.name or '默认工作区')
            cleaned.append({
                'id': wid,
                'name': lbl[:48],
                'path': legacy_str,
                'auto_children': False,
            })
            default_id = wid
        else:
            default_id = str(doc.get('default_id') or '').strip()
            if not any(it['id'] == default_id for it in cleaned):
                default_id = matched_legacy['id'] if matched_legacy else cleaned[0]['id']
        return {'schema': SCHEMA, 'default_id': default_id, 'items': cleaned}

    def _save_raw(self, doc: dict) -> None:
        ensure_directory(self.path.parent)
        payload = {
            'schema': SCHEMA,
            'default_id': doc['default_id'],
            'updated_at': round(time.time(), 2),
            'items': doc['items'][:MAX_ITEMS],
        }
        body = (json.dumps(payload, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
        tmp = self.path.parent / ('.workspaces-' + uuid.uuid4().hex[:12] + '.tmp')
        fd = new_private_fd(tmp)
        try:
            with os.fdopen(fd, 'wb') as f:
                f.write(body)
                f.flush()
                os.fsync(f.fileno())
            native_replace(self.path, tmp)
        finally:
            tmp.unlink(missing_ok=True)

    def _discover_children(self, parent_item: dict) -> list[dict]:
        p = Path(parent_item['path'])
        if not p.is_dir():
            return []
        try:
            subdirs = [
                d for d in p.iterdir()
                if d.is_dir() and not d.is_symlink()
                and not d.name.startswith('.')
                and d.name not in SKIP_CHILD_NAMES
            ]
        except OSError:
            return []
        subdirs.sort(key=lambda d: (0 if _is_project_dir(d) else 1, d.name.lower()))
        out = []
        for child in subdirs[:MAX_CHILDREN_PER_PARENT]:
            try:
                c_res = str(child.resolve())
            except OSError:
                continue
            cid = _ws_id_for_path(c_res, prefix='sub_')
            out.append({
                'id': cid,
                'name': f"{parent_item['name']} / {child.name}"[:56],
                'short_name': child.name[:40],
                'path': c_res,
                'is_default': False,
                'auto_children': False,
                'auto_discovered': True,
                'parent_id': parent_item['id'],
                'exists': True,
            })
        return out

    def list_all(self, *, include_discovered: bool = True) -> list[dict]:
        doc = self._load_raw()
        default_id = doc['default_id']
        out: list[dict] = []
        seen_paths = set()
        for it in doc['items']:
            p_obj = Path(it['path'])
            exists = p_obj.is_dir()
            norm = os.path.normcase(os.path.normpath(it['path']))
            seen_paths.add(norm)
            row = {
                'id': it['id'],
                'name': it['name'],
                'short_name': (p_obj.name or it['name'])[:40],
                'path': it['path'],
                'is_default': it['id'] == default_id,
                'auto_children': bool(it.get('auto_children')),
                'auto_discovered': False,
                'exists': exists,
            }
            out.append(row)
        if include_discovered:
            for it in doc['items']:
                if not it.get('auto_children'):
                    continue
                for sub in self._discover_children(it):
                    norm = os.path.normcase(os.path.normpath(sub['path']))
                    if norm in seen_paths:
                        continue
                    seen_paths.add(norm)
                    out.append(sub)
                    if len(out) >= MAX_DISCOVERED_TOTAL:
                        break
                if len(out) >= MAX_DISCOVERED_TOTAL:
                    break
        return out

    def default_workspace(self) -> dict:
        items = self.list_all(include_discovered=False)
        return next((it for it in items if it['is_default']), items[0])

    def save_workspace(
        self,
        path: str | Path,
        *,
        name: str | None = None,
        auto_children: bool | None = None,
        set_default: bool = True,
    ) -> dict:
        resolved = self._validate_folder(path, allow_create_default=True)
        p_str = str(resolved)
        p_norm = os.path.normcase(os.path.normpath(p_str))
        doc = self._load_raw()
        existing = next(
            (it for it in doc['items'] if os.path.normcase(os.path.normpath(it['path'])) == p_norm),
            None,
        )
        clean_name = (str(name).strip()[:48] if isinstance(name, str) and name.strip() else '')
        if existing is not None:
            existing['path'] = p_str
            if clean_name:
                existing['name'] = clean_name
            if auto_children is not None:
                existing['auto_children'] = bool(auto_children)
            target_id = existing['id']
        else:
            if len(doc['items']) >= MAX_ITEMS:
                raise Conflict('workspace_limit_reached')
            target_id = _ws_id_for_path(p_str)
            doc['items'].append({
                'id': target_id,
                'name': clean_name or resolved.name or '工作目录',
                'path': p_str,
                'auto_children': bool(auto_children),
            })
        if set_default:
            doc['default_id'] = target_id
        self._save_raw(doc)
        return next(it for it in self.list_all(include_discovered=False) if it['id'] == target_id)

    def set_default(self, ws_id_or_path: str) -> dict:
        key = str(ws_id_or_path or '').strip()
        if not key:
            raise Conflict('workspace_not_found')
        all_items = self.list_all(include_discovered=True)
        matched = next((it for it in all_items if it['id'] == key), None)
        if matched is None:
            norm = os.path.normcase(os.path.normpath(key))
            matched = next((it for it in all_items if os.path.normcase(os.path.normpath(it['path'])) == norm), None)
        if matched is None:
            raise Conflict('workspace_not_found')
        # If setting an auto-discovered child as default, promote it into explicit items
        return self.save_workspace(matched['path'], name=matched.get('short_name') or matched['name'], set_default=True)

    def remove_workspace(self, ws_id: str) -> dict:
        key = str(ws_id or '').strip()
        doc = self._load_raw()
        idx = next((i for i, it in enumerate(doc['items']) if it['id'] == key), -1)
        if idx < 0:
            raise Conflict('workspace_not_found')
        if len(doc['items']) <= 1:
            raise Conflict('workspace_cannot_remove_last')
        removed = doc['items'].pop(idx)
        if doc['default_id'] == removed['id']:
            doc['default_id'] = doc['items'][0]['id']
        self._save_raw(doc)
        return self.default_workspace()

    def resolve_workspace(self, ws_id: str | None = None, *, fallback: str | Path | None = None) -> dict:
        all_items = self.list_all(include_discovered=True)
        chosen = None
        if ws_id and isinstance(ws_id, str):
            chosen = next((it for it in all_items if it['id'] == ws_id), None)
        if chosen is None:
            chosen = next((it for it in all_items if it.get('is_default')), None) or (all_items[0] if all_items else None)
        if chosen is not None:
            p = Path(chosen['path']).expanduser()
            if not p.exists() and p.name == 'ANet':
                try:
                    p.mkdir(parents=True, exist_ok=True)
                except OSError:
                    pass
            if p.is_dir():
                return {
                    'id': chosen['id'],
                    'name': chosen['name'],
                    'path': str(p.resolve()),
                    'is_default': bool(chosen.get('is_default')),
                }
        fb = Path(fallback or (self.home / 'ANet')).expanduser()
        fb.mkdir(parents=True, exist_ok=True)
        fb_res = str(fb.resolve())
        return {
            'id': _ws_id_for_path(fb_res),
            'name': fb.name or '默认工作区',
            'path': fb_res,
            'is_default': True,
        }

    def public_capabilities_view(self) -> list[dict]:
        items = self.list_all(include_discovered=True)
        out = []
        for it in items[:MAX_DISCOVERED_TOTAL]:
            if not it.get('exists', True) and Path(it['path']).name != 'ANet':
                continue
            out.append({
                'id': it['id'],
                'name': it['name'][:56],
                'path_hint': it['path'][:180],
                'is_default': bool(it.get('is_default')),
                'auto_discovered': bool(it.get('auto_discovered')),
            })
        return out
