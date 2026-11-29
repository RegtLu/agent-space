"""Local multi-agent endpoints and Role Profiles (角色画像) for a single device.

Allows one computer to expose multiple installed agent harnesses (Codex, Claude Code,
DeepSeek Harness) simultaneously AND define specialized Role Profiles binding a
harness, default model, reasoning effort, workspace, and role prompt.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import uuid

from .client_config import ensure_directory, envelope
from .network import new_private_fd, plain
from .workbuddy_mcp import Conflict, native_replace, parse, read_bytes

SCHEMA = 'anet-role-profiles/1'
SUPPORTED_HARNESSES = ('codex', 'claude_code', 'deepseek_harness')
HARNESS_LABELS = {
    'codex': 'Codex',
    'claude_code': 'Claude Code',
    'deepseek_harness': 'DeepSeek Harness',
}
PROFILE_ID_RE = re.compile(r'^[a-z0-9][a-z0-9_-]{1,39}$')
MODEL_ID_RE = re.compile(r'^[A-Za-z0-9._:-]{1,64}$')
EFFORTS = ('low', 'medium', 'high', 'xhigh')
EFFORTS_WITH_AUTO = ('auto', 'low', 'medium', 'high', 'xhigh')


def check_harness_auth(harness: str, home: Path | None = None, node: Path | None = None) -> tuple[bool, str]:
    """Zero-token, secret-free local check whether an installed harness has credentials configured."""
    home_dir = home or Path.home()
    if harness == 'codex':
        if os.environ.get('OPENAI_API_KEY'):
            return True, ''
        codex_home = Path(os.environ.get('CODEX_HOME') or (home_dir / '.codex'))
        auth_p = codex_home / 'auth.json'
        if auth_p.is_file():
            try:
                auth_data = json.loads(auth_p.read_text(encoding='utf-8', errors='replace'))
                if isinstance(auth_data, dict) and (auth_data.get('tokens') or auth_data.get('OPENAI_API_KEY')):
                    return True, ''
            except (OSError, ValueError):
                pass
        cfg_toml = codex_home / 'config.toml'
        if cfg_toml.is_file():
            try:
                txt = cfg_toml.read_text(encoding='utf-8', errors='replace')
                env_m = re.search(r'^\s*env_key\s*=\s*["\']([^"\']+)["\']', txt, re.M)
                if env_m and os.environ.get(env_m.group(1).strip()):
                    return True, ''
                if re.search(r'^\s*base_url\s*=\s*["\']https?://', txt, re.M) and 'requires_openai_auth = false' in txt:
                    return True, ''
            except OSError:
                pass
        if node and (node / 'taskd/selftest.json').is_file():
            try:
                st = json.loads((node / 'taskd/selftest.json').read_text(encoding='utf-8', errors='replace'))
                if isinstance(st, dict) and st.get('ok') is True:
                    return True, ''
            except (OSError, ValueError):
                pass
        return False, '尚未登录 Codex（请运行 codex login 或在桌面端点击去登录）'

    if harness == 'claude_code':
        if any(os.environ.get(k) for k in ('ANTHROPIC_API_KEY', 'CLAUDE_CODE_OAUTH_TOKEN', 'ANTHROPIC_AUTH_TOKEN')):
            return True, ''
        cred_p = home_dir / '.claude/.credentials.json'
        if cred_p.is_file():
            try:
                cred = json.loads(cred_p.read_text(encoding='utf-8', errors='replace'))
                if isinstance(cred, dict) and (cred.get('claudeAiOauth') or cred.get('accessToken')):
                    return True, ''
            except (OSError, ValueError):
                pass
        set_p = home_dir / '.claude/settings.json'
        if set_p.is_file():
            try:
                st = json.loads(set_p.read_text(encoding='utf-8', errors='replace'))
                if isinstance(st, dict):
                    env_block = st.get('env') if isinstance(st.get('env'), dict) else {}
                    if st.get('apiKeyHelper') or env_block.get('ANTHROPIC_API_KEY') or env_block.get('ANTHROPIC_AUTH_TOKEN'):
                        return True, ''
            except (OSError, ValueError):
                pass
        cj_p = home_dir / '.claude.json'
        if cj_p.is_file():
            try:
                cj = json.loads(cj_p.read_text(encoding='utf-8', errors='replace'))
                if isinstance(cj, dict) and (cj.get('oauthAccount') or cj.get('primaryApiKey')):
                    return True, ''
            except (OSError, ValueError):
                pass
        if sys.platform == 'darwin' and Path('/usr/bin/security').is_file():
            try:
                r = subprocess.run(
                    ['/usr/bin/security', 'find-generic-password', '-s', 'Claude Code-credentials'],
                    capture_output=True,
                    timeout=1.5,
                )
                if r.returncode == 0:
                    return True, ''
            except (OSError, subprocess.SubprocessError):
                pass
        return False, '尚未登录 Claude Code（请在本机终端运行 claude 完成 /login）'

    if harness == 'deepseek_harness':
        if os.environ.get('DEEPSEEK_API_KEY') or os.environ.get('OPENAI_API_KEY'):
            return True, ''
        for p in (home_dir / '.deepseek', home_dir / '.dsh', (node / 'portal/harness-executor.json') if node else None):
            if p and p.exists():
                return True, ''
        return False, '尚未配置 DeepSeek 模型密钥'

    return True, ''


def _candidate_executables(harness: str, home: Path, harness_cfg: dict) -> list[Path]:
    out: list[Path] = []
    explicit = ((harness_cfg.get('harnesses') or {}).get(harness) or {}).get('executable')
    if isinstance(explicit, str) and explicit.strip():
        out.append(Path(explicit))
    is_win = os.name == 'nt'
    if harness == 'codex':
        w = shutil.which('codex.exe' if is_win else 'codex') or shutil.which('codex')
        if w:
            out.append(Path(w))
        rel_dir = home / '.codex/packages/standalone/releases'
        if rel_dir.is_dir():
            for bin_name in (('codex.exe', 'codex') if is_win else ('codex',)):
                out.extend(sorted(rel_dir.glob(f'*/bin/{bin_name}'), reverse=True))
        if is_win:
            local_app = Path(os.environ.get('LOCALAPPDATA', str(home / 'AppData/Local')))
            out.append(local_app / 'Programs/OpenAI/Codex/bin/codex.exe')
            out.extend(sorted((local_app / 'ANetDesktop/components').glob('codex*/codex.exe'), reverse=True))
    elif harness == 'claude_code':
        w = shutil.which('claude.exe' if is_win else 'claude') or shutil.which('claude')
        if w:
            out.append(Path(w))
        for sub in ('.local/bin/claude.exe', '.local/bin/claude', '.claude/local/claude.exe', '.claude/local/claude'):
            out.append(home / sub)
        if is_win:
            local_app = Path(os.environ.get('LOCALAPPDATA', str(home / 'AppData/Local')))
            out.extend(sorted((local_app / 'ANetDesktop/runtimes').glob('python-*/Lib/site-packages/claude_agent_sdk/_bundled/claude.exe'), reverse=True))
            out.extend(sorted((local_app / 'ANetDesktop/components').glob('claude*/claude.exe'), reverse=True))
    elif harness == 'deepseek_harness':
        w = shutil.which('dsh.exe' if is_win else 'dsh') or shutil.which('dsh')
        if w:
            out.append(Path(w))
    return out


def discover_harness_binary(harness: str, home: Path | None = None, harness_cfg: dict | None = None) -> str | None:
    home_dir = home or Path.home()
    cfg = harness_cfg if isinstance(harness_cfg, dict) else {}
    for cand in _candidate_executables(harness, home_dir, cfg):
        try:
            if cand.is_file():
                return str(cand.resolve())
        except OSError:
            continue
    return None


def model_catalog_for_harness(harness: str, home: Path | None = None, harness_cfg: dict | None = None) -> dict:
    home_dir = home or Path.home()
    cfg = harness_cfg if isinstance(harness_cfg, dict) else {}
    if harness == 'codex':
        models = []
        default_model = None
        default_effort = 'medium'
        codex_home = Path(os.environ.get('CODEX_HOME') or (home_dir / '.codex'))
        cfg_toml = codex_home / 'config.toml'
        if cfg_toml.is_file():
            try:
                txt = cfg_toml.read_text(encoding='utf-8', errors='replace')
                m = re.search(r'^model\s*=\s*["\']([^"\']+)["\']', txt, re.M)
                if m and MODEL_ID_RE.fullmatch(m.group(1).strip()):
                    default_model = m.group(1).strip()
                me = re.search(r'^model_reasoning_effort\s*=\s*["\']([^"\']+)["\']', txt, re.M)
                if me and me.group(1).strip() in EFFORTS:
                    default_effort = me.group(1).strip()
            except OSError:
                pass
        cache_path = codex_home / 'models_cache.json'
        if cache_path.is_file():
            try:
                raw = json.loads(cache_path.read_text(encoding='utf-8'))
                items = raw.get('models') if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
                seen = set()
                for row in items or []:
                    if not isinstance(row, dict):
                        continue
                    slug = row.get('slug') or row.get('id')
                    vis = row.get('visibility', 'list')
                    if vis not in ('list', 'default', None) or not isinstance(slug, str) or not MODEL_ID_RE.fullmatch(slug) or slug in seen:
                        continue
                    seen.add(slug)
                    effs = [
                        lvl.get('effort') if isinstance(lvl, dict) else lvl
                        for lvl in (row.get('supported_reasoning_levels') or [])
                    ]
                    effs = [e for e in effs if e in EFFORTS] or list(EFFORTS)
                    models.append({'id': slug, 'label': str(row.get('display_name') or slug)[:48], 'efforts': effs})
                    if len(models) >= 12:
                        break
            except (OSError, ValueError):
                pass
        if not models:
            for mid in ([default_model] if default_model else []) + ['gpt-5.4', 'gpt-5.3-codex', 'gpt-5.4-mini']:
                if mid and all(x['id'] != mid for x in models):
                    models.append({'id': mid, 'label': mid, 'efforts': list(EFFORTS)})
        return {
            'default_model': default_model or models[0]['id'],
            'default_effort': default_effort,
            'efforts': list(EFFORTS),
            'available': models,
        }
    if harness == 'claude_code':
        avail = [
            {'id': 'claude-sonnet-4-6', 'label': 'claude-sonnet-4-6 (均衡推荐)', 'efforts': ['low', 'medium', 'high']},
            {'id': 'claude-opus-4-6', 'label': 'claude-opus-4-6 (深度架构)', 'efforts': ['low', 'medium', 'high']},
            {'id': 'claude-haiku-4-5', 'label': 'claude-haiku-4-5 (极速轻量)', 'efforts': ['low', 'medium']},
        ]
        return {
            'default_model': 'claude-sonnet-4-6',
            'default_effort': 'medium',
            'efforts': ['low', 'medium', 'high'],
            'available': avail,
        }
    dsh = ((cfg.get('harnesses') or {}).get('deepseek_harness') or {})
    dm = dsh.get('model') if isinstance(dsh.get('model'), str) and MODEL_ID_RE.fullmatch(dsh['model']) else 'deepseek-chat'
    avail = [{'id': dm, 'label': dm, 'efforts': ['low', 'medium', 'high']}]
    for extra in ('deepseek-chat', 'deepseek-reasoner'):
        if extra != dm:
            avail.append({'id': extra, 'label': extra, 'efforts': ['low', 'medium', 'high']})
    return {
        'default_model': dm,
        'default_effort': 'medium',
        'efforts': ['low', 'medium', 'high'],
        'available': avail,
    }


def _slugify(name: str) -> str:
    ascii_part = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')
    if ascii_part and len(ascii_part) >= 2:
        return ascii_part[:32]
    digest = hashlib.sha256((name + ':' + str(time.time())).encode('utf-8')).hexdigest()[:8]
    return 'role-' + digest


class ProfileRegistry:
    """Manages built-in local harness endpoints and custom Role Profiles."""

    def __init__(self, context: dict | str | Path | None = None):
        if isinstance(context, (str, Path)):
            self.context = {'anet_root': str(context)}
        else:
            self.context = context or {}
        node_raw = self.context.get('anet_root') or (
            Path(self.context['node_root']).parent if self.context.get('node_root') else Path.home() / '.anet'
        )
        self.node = plain(node_raw)
        self.home = plain(self.context.get('config_home', Path.home()))
        self.client_dir = self.node / 'client'
        self.path = self.client_dir / 'profiles.json'
        self.harness_cfg = self._load_harness_cfg()

    def _load_harness_cfg(self) -> dict:
        cfg_path = self.context.get('harness_config_path')
        candidates = [Path(cfg_path)] if cfg_path else []
        candidates.append(self.client_dir / 'harness-config.json')
        for p in candidates:
            try:
                if p.is_file():
                    return json.loads(p.read_text(encoding='utf-8-sig'))
            except (OSError, ValueError):
                continue
        return {}

    def default_workspace(self) -> str:
        settings = parse(read_bytes(self.client_dir / 'settings.json'))
        if isinstance(settings.get('workspace'), str) and settings['workspace'].strip():
            return settings['workspace'].strip()
        taskd_cfg = parse(read_bytes(self.node / 'taskd/config.json'))
        if isinstance(taskd_cfg.get('work_dir'), str) and taskd_cfg['work_dir'].strip():
            return taskd_cfg['work_dir'].strip()
        return str(self.home / 'ANet')

    def _read_store(self) -> dict:
        raw = read_bytes(self.path)
        data = parse(raw) if raw else {}
        if data and data.get('schema') not in (None, SCHEMA):
            raise Conflict('profiles_schema_invalid')
        return {
            'builtin_overrides': data.get('builtin_overrides') if isinstance(data.get('builtin_overrides'), dict) else {},
            'profiles': data.get('profiles') if isinstance(data.get('profiles'), list) else [],
        }

    def _write_store(self, store: dict) -> None:
        ensure_directory(self.client_dir)
        payload = {
            'schema': SCHEMA,
            'updated_at': round(time.time(), 2),
            'builtin_overrides': store.get('builtin_overrides') or {},
            'profiles': store.get('profiles') or [],
        }
        body = (json.dumps(payload, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
        tmp = self.path.parent / ('.profiles-' + uuid.uuid4().hex[:12] + '.tmp')
        fd = new_private_fd(tmp)
        try:
            with os.fdopen(fd, 'wb') as f:
                f.write(body)
                f.flush()
                os.fsync(f.fileno())
            native_replace(self.path, tmp)
        finally:
            tmp.unlink(missing_ok=True)

    def installed_harnesses(self) -> dict[str, str]:
        found: dict[str, str] = {}
        for h in SUPPORTED_HARNESSES:
            exe = discover_harness_binary(h, self.home, self.harness_cfg)
            if exe:
                found[h] = exe
        return found

    def list_all(self, *, only_enabled: bool = False, include_models: bool = True) -> list[dict]:
        store = self._read_store()
        installed = self.installed_harnesses()
        default_ws = self.default_workspace()
        overrides = store['builtin_overrides']
        catalogs = {
            h: model_catalog_for_harness(h, self.home, self.harness_cfg)
            for h in SUPPORTED_HARNESSES
        } if include_models else {}

        auth_states = {
            h: check_harness_auth(h, self.home, self.node) if h in installed else (False, '尚未安装该软件')
            for h in SUPPORTED_HARNESSES
        }

        items: list[dict] = []
        # 1. Built-in software endpoints for installed harnesses
        for h in SUPPORTED_HARNESSES:
            exe = installed.get(h)
            ov = overrides.get(h) if isinstance(overrides.get(h), dict) else {}
            is_installed = bool(exe)
            auth_ok, auth_hint = auth_states[h]
            enabled = bool(ov.get('enabled', True)) and is_installed
            if only_enabled and not enabled:
                continue
            cat = catalogs.get(h) or {}
            model = ov.get('model') if isinstance(ov.get('model'), str) else ''
            effort = ov.get('reasoning_effort') if ov.get('reasoning_effort') in EFFORTS_WITH_AUTO else ''
            ws = ov.get('workspace') if isinstance(ov.get('workspace'), str) and ov.get('workspace') else default_ws
            prompt = str(ov.get('role_prompt') or '')[:2000]
            row = {
                'id': h,
                'name': str(ov.get('name') or HARNESS_LABELS[h])[:40],
                'harness': h,
                'harness_label': HARNESS_LABELS[h],
                'builtin': True,
                'installed': is_installed,
                'auth_ready': auth_ok,
                'auth_hint': auth_hint,
                'enabled': enabled,
                'executable': exe,
                'model': model,
                'default_model': model or cat.get('default_model') or '',
                'reasoning_effort': effort,
                'default_effort': effort or cat.get('default_effort') or 'auto',
                'workspace': ws,
                'role_prompt': prompt,
                'description': prompt[:100] if prompt else f'本机 {HARNESS_LABELS[h]} 智能体端点',
            }
            if include_models:
                row['models'] = cat
            items.append(row)

        # 2. User-defined Role Profiles
        for raw in store['profiles']:
            if not isinstance(raw, dict):
                continue
            pid = str(raw.get('id') or '').strip()
            h = str(raw.get('harness') or '').strip()
            if not PROFILE_ID_RE.fullmatch(pid) or pid in SUPPORTED_HARNESSES or h not in SUPPORTED_HARNESSES:
                continue
            exe = installed.get(h)
            is_installed = bool(exe)
            auth_ok, auth_hint = auth_states[h]
            enabled = bool(raw.get('enabled', True)) and is_installed
            if only_enabled and not enabled:
                continue
            cat = catalogs.get(h) or {}
            model = raw.get('model') if isinstance(raw.get('model'), str) else ''
            effort = raw.get('reasoning_effort') if raw.get('reasoning_effort') in EFFORTS_WITH_AUTO else ''
            ws = raw.get('workspace') if isinstance(raw.get('workspace'), str) and raw.get('workspace') else default_ws
            prompt = str(raw.get('role_prompt') or '')[:2000]
            row = {
                'id': pid,
                'name': str(raw.get('name') or pid)[:40],
                'harness': h,
                'harness_label': HARNESS_LABELS[h],
                'builtin': False,
                'installed': is_installed,
                'auth_ready': auth_ok,
                'auth_hint': auth_hint,
                'enabled': enabled,
                'executable': exe,
                'model': model,
                'default_model': model or cat.get('default_model') or '',
                'reasoning_effort': effort,
                'default_effort': effort or cat.get('default_effort') or 'auto',
                'workspace': ws,
                'role_prompt': prompt,
                'description': prompt[:100] if prompt else f'{HARNESS_LABELS[h]} 角色画像',
            }
            if include_models:
                row['models'] = cat
            items.append(row)
        return items

    def public_capabilities_view(self) -> list[dict]:
        """Content-safe summary advertised via taskd capabilities heartbeat (no local paths)."""
        out = []
        for p in self.list_all(only_enabled=True, include_models=True)[:16]:
            out.append({
                'id': p['id'],
                'name': p['name'],
                'harness': p['harness'],
                'builtin': p['builtin'],
                'auth_ready': bool(p.get('auth_ready', True)),
                'auth_hint': str(p.get('auth_hint') or '')[:80],
                'default_model': p['default_model'],
                'default_effort': p['default_effort'],
                'description': p['description'][:80],
                'models': p.get('models'),
            })
        return out

    def resolve(self, target_id: str | None) -> dict | None:
        if not target_id or not isinstance(target_id, str):
            return None
        tid = target_id.strip()
        for item in self.list_all(only_enabled=True, include_models=True):
            if item['id'] == tid:
                return item
        # Allow case-insensitive match by name for convenience in local_call
        lower = tid.lower()
        for item in self.list_all(only_enabled=True, include_models=True):
            if item['name'].lower() == lower:
                return item
        return None

    def save(self, data: dict) -> dict:
        if not isinstance(data, dict):
            raise ValueError('角色配置格式不正确。')
        pid = str(data.get('id') or '').strip()
        name = str(data.get('name') or '').strip()
        harness = str(data.get('harness') or 'codex').strip()
        if harness not in SUPPORTED_HARNESSES:
            raise ValueError('不支持的智能体软件类型。')
        model = str(data.get('model') or '').strip()
        if model and not MODEL_ID_RE.fullmatch(model):
            raise ValueError('默认模型名称格式无效。')
        effort = str(data.get('reasoning_effort') or '').strip()
        if effort and effort not in EFFORTS_WITH_AUTO:
            raise ValueError('推理强度档位无效。')
        workspace = str(data.get('workspace') or '').strip()
        if workspace:
            ws_path = plain(Path(workspace).expanduser())
            if not ws_path.is_dir():
                raise ValueError('指定的工作目录不存在。')
            workspace = str(ws_path)
        role_prompt = str(data.get('role_prompt') or '').strip()
        if len(role_prompt) > 2000:
            raise ValueError('角色职责说明最长 2000 个字符。')
        enabled = bool(data.get('enabled', True))

        store = self._read_store()
        if pid in SUPPORTED_HARNESSES:
            # Updating built-in software endpoint preferences
            ov = dict(store['builtin_overrides'].get(pid) or {})
            if name:
                ov['name'] = name[:40]
            ov['model'] = model
            ov['reasoning_effort'] = effort
            ov['workspace'] = workspace
            ov['role_prompt'] = role_prompt
            ov['enabled'] = enabled
            store['builtin_overrides'][pid] = ov
            self._write_store(store)
            return next(x for x in self.list_all() if x['id'] == pid)

        if not name or len(name) > 40:
            raise ValueError('请输入 1–40 个字符的角色名称。')
        if not pid:
            base = _slugify(name)
            existing_ids = {x.get('id') for x in store['profiles']} | set(SUPPORTED_HARNESSES)
            pid = base
            idx = 2
            while pid in existing_ids:
                pid = f'{base[:34]}-{idx}'
                idx += 1
        elif not PROFILE_ID_RE.fullmatch(pid):
            raise ValueError('角色标识需为 2–40 位小写字母、数字、连字符或下划线。')

        record = {
            'id': pid,
            'name': name,
            'harness': harness,
            'model': model,
            'reasoning_effort': effort,
            'workspace': workspace,
            'role_prompt': role_prompt,
            'enabled': enabled,
            'updated_at': round(time.time(), 2),
        }
        profiles = [x for x in store['profiles'] if isinstance(x, dict) and x.get('id') != pid]
        if len(profiles) >= 24:
            raise ValueError('自定义角色画像最多可创建 24 个。')
        profiles.append(record)
        store['profiles'] = profiles
        self._write_store(store)
        return next(x for x in self.list_all() if x['id'] == pid)

    def remove(self, profile_id: str) -> bool:
        pid = str(profile_id or '').strip()
        if not pid:
            raise ValueError('请指定要移除的角色标识。')
        if pid in SUPPORTED_HARNESSES:
            raise ValueError('内置软件端点不可删除，可将其设为停用。')
        store = self._read_store()
        before = len(store['profiles'])
        store['profiles'] = [x for x in store['profiles'] if isinstance(x, dict) and x.get('id') != pid]
        if len(store['profiles']) == before:
            raise ValueError('未找到该角色画像。')
        self._write_store(store)
        return True

    def toggle(self, profile_id: str, enabled: bool) -> dict:
        pid = str(profile_id or '').strip()
        store = self._read_store()
        if pid in SUPPORTED_HARNESSES:
            ov = dict(store['builtin_overrides'].get(pid) or {})
            ov['enabled'] = bool(enabled)
            store['builtin_overrides'][pid] = ov
            self._write_store(store)
            return next(x for x in self.list_all() if x['id'] == pid)
        for row in store['profiles']:
            if isinstance(row, dict) and row.get('id') == pid:
                row['enabled'] = bool(enabled)
                self._write_store(store)
                return next(x for x in self.list_all() if x['id'] == pid)
        raise ValueError('未找到该角色画像。')


def execute(request: dict, context: dict) -> dict:
    reg = ProfileRegistry(context)
    op = request.get('operation') or request.get('subaction') or 'list'
    if op == 'list':
        items = reg.list_all(only_enabled=bool(request.get('only_enabled', False)), include_models=True)
        catalogs = {h: model_catalog_for_harness(h, reg.home, reg.harness_cfg) for h in SUPPORTED_HARNESSES}
        installed = reg.installed_harnesses()
        return envelope(
            profiles=items,
            harnesses=[
                {
                    'id': h,
                    'name': HARNESS_LABELS[h],
                    'installed': h in installed,
                    'auth_ready': check_harness_auth(h, reg.home, reg.node)[0] if h in installed else False,
                    'auth_hint': check_harness_auth(h, reg.home, reg.node)[1] if h in installed else '尚未安装该软件',
                    'models': catalogs[h],
                }
                for h in SUPPORTED_HARNESSES
            ],
            default_workspace=reg.default_workspace(),
        )
    if op == 'save':
        saved = reg.save(request.get('profile') if isinstance(request.get('profile'), dict) else request)
        return envelope(profile=saved, profiles=reg.list_all(), message=f'已保存角色「{saved["name"]}」。')
    if op == 'remove':
        reg.remove(request.get('id') or request.get('profile_id'))
        return envelope(profiles=reg.list_all(), message='已移除角色画像。')
    if op == 'toggle':
        updated = reg.toggle(request.get('id') or request.get('profile_id'), bool(request.get('enabled', True)))
        return envelope(profile=updated, profiles=reg.list_all(), message=f'已更新「{updated["name"]}」状态。')
    raise ValueError('不支持的角色画像操作。')
