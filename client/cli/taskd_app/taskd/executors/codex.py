"""Codex CLI adapter (`codex exec`, `codex exec resume`).

Verified against codex-cli 0.166.0: the first --json event is {"type":"thread.started","thread_id":…};
`exec resume <id>` continues that session and takes --output-schema and -o, but not -s or -C, so the
sandbox mode is passed as `-c sandbox_mode=…` and the working directory as the process's cwd.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from ..activity import emit_step
from ..platform import proc
from .base import ExecResult, Executor, classify_auto_effort

SANDBOXES = ('read-only', 'workspace-write', 'danger-full-access')
REASONING_EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')
MODEL_ID_RE = re.compile(r'^[A-Za-z0-9._:-]{1,64}$')
_CFG_MODEL_RE = re.compile(r'^\s*model\s*=\s*"([A-Za-z0-9._:-]{1,64})"', re.M)
_CFG_EFFORT_RE = re.compile(r'^\s*model_reasoning_effort\s*=\s*"([a-z]{2,12})"', re.M)
_CFG_PLUGIN_RE = re.compile(r'^\[plugins\."([^"\r\n]{1,120})"\]', re.M)
_CFG_NODE_REPL_RE = re.compile(r'^\[mcp_servers\.node_repl(?:\]|\.)', re.M)
_CFG_WIN_ELEVATED_RE = re.compile(r'\[windows\][^\[]*?^\s*sandbox\s*=\s*"elevated"', re.M)


def _parse_codex_event(line, usage_box, resumed=False, turn_done=None, last_msg=None):
    if not line or not line.startswith('{'):
        return
    try:
        ev = json.loads(line)
    except ValueError:
        return
    etype = ev.get('type') or ''
    if etype == 'thread.started':
        emit_step('session', '已复用原生会话' if resumed else '已建立执行会话')
    elif etype == 'turn.started':
        emit_step('thinking', '正在分析任务意图与上下文')
    elif etype == 'turn.completed':
        if turn_done is not None:
            turn_done[0] = True
        usage = ev.get('usage')
        if isinstance(usage, dict):
            usage_box.update({k: usage[k] for k in ('input_tokens', 'cached_input_tokens', 'output_tokens') if isinstance(usage.get(k), int)})
    elif etype in ('item.started', 'item.updated', 'item.completed'):
        item = ev.get('item') or {}
        itype = item.get('type') or ''
        if itype == 'command_execution':
            cmd = item.get('command') or ''
            if etype == 'item.updated':
                agg = str(item.get('aggregated_output') or '').strip()
                if agg:
                    tail = [ln.strip() for ln in agg.splitlines() if ln.strip()]
                    if tail:
                        emit_step('command', '命令运行中 · 实时输出', tail[-1][:110])
            else:
                label = '命令执行完成' if etype == 'item.completed' else '正在执行命令'
                emit_step('command', label, cmd)
        elif itype == 'file_change':
            changes = item.get('changes') or []
            paths = [c.get('path', '') for c in changes if isinstance(c, dict) and c.get('path')]
            label = '文件修改完成' if etype == 'item.completed' else '正在修改文件'
            emit_step('file_edit', label, ', '.join(paths[:3]))
        elif itype in ('mcp_tool_call', 'tool_call'):
            tool = item.get('tool') or item.get('name') or ''
            label = '工具调用完成' if etype == 'item.completed' else '正在调用工具'
            emit_step('tool_call', label, tool)
        elif itype == 'reasoning':
            text = (item.get('text') or '').strip()
            if text:
                headline = text.splitlines()[0].strip('*# ')[:110]
                emit_step('thinking', '正在思考推理', headline or text[:110])
            elif etype == 'item.started':
                emit_step('thinking', '正在深度思考推理', '梳理执行路径与回答要点…')
        elif itype == 'agent_message':
            text = item.get('text') or ''
            if text:
                if etype == 'item.completed' and last_msg is not None:
                    last_msg[0] = text
                emit_step('streaming', '正在整理回复', preview=text[-360:])
            elif etype == 'item.started':
                emit_step('streaming', '正在生成答复内容…')


def thread_id(events):
    for line in events.splitlines():
        line = line.strip()
        if not line.startswith('{'):
            continue
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get('type') == 'thread.started' and isinstance(e.get('thread_id'), str):
            return e['thread_id']
    return None


class CodexExecutor(Executor):
    name = 'codex'
    caps = {'resume': True, 'assign_session': False, 'schema': True, 'images': True}
    accepts_model_selection = True
    accepts_sandbox_override = True

    def __init__(self, command=None, sandbox='danger-full-access', model=None, codex_home=None, config=(),
                 native_goals=True, native_endpoint=None, native_token_file=None,
                 approval_policy=None, mcp_auto_confirm=(), preauthorize_permissions=False,
                 native_response_bytes=64 * 1024 * 1024,
                 reasoning_effort=None, slim_desktop_bloat=True, keep_plugins=()):
        self.command = command or shutil.which('codex') or 'codex'
        if sandbox not in SANDBOXES:
            raise ValueError('codex sandbox must be one of %s' % ', '.join(SANDBOXES))
        if approval_policy is not None and approval_policy not in ('never', 'on-request', 'untrusted', 'on-failure'):
            raise ValueError('invalid owner approval policy')
        if not isinstance(mcp_auto_confirm, (list, tuple)) or any(s != 'anet' for s in mcp_auto_confirm):
            raise ValueError('only ANet confirmations can be preauthorized')
        if type(preauthorize_permissions) is not bool:
            raise ValueError('local preauthorization must be boolean')
        if reasoning_effort is not None and reasoning_effort not in REASONING_EFFORTS:
            raise ValueError('invalid reasoning_effort %r' % (reasoning_effort,))
        self.preauthorize_permissions = preauthorize_permissions
        self.approval_policy = approval_policy
        self.mcp_auto_confirm = tuple(mcp_auto_confirm)
        self.sandbox, self.model = sandbox, model
        self.codex_home = str(codex_home) if codex_home else None
        self.config = list(config)
        self.reasoning_effort = reasoning_effort
        self.slim_desktop_bloat = bool(slim_desktop_bloat)
        self.keep_plugins = set(keep_plugins or ())
        self.native_goals, self.native_endpoint = native_goals, native_endpoint
        self.native_token_file = native_token_file
        if type(native_response_bytes) is not int or not 1024 * 1024 <= native_response_bytes <= 256 * 1024 * 1024:
            raise ValueError('native_response_bytes must be between 1 MiB and 256 MiB')
        self.native_response_bytes = native_response_bytes
        self._native_capability = None
        self._home_cache_key = None
        self._home_cache_val = None

    def _effective_codex_home(self):
        if self.codex_home:
            return Path(self.codex_home)
        env_home = os.environ.get('CODEX_HOME')
        if env_home:
            return Path(env_home)
        return Path.home() / '.codex'

    def _inspect_home(self):
        home = self._effective_codex_home()
        cfg_file = home / 'config.toml'
        mc_file = home / 'models_cache.json'
        try:
            k1 = cfg_file.stat().st_mtime_ns if cfg_file.is_file() else 0
        except OSError:
            k1 = 0
        try:
            k2 = mc_file.stat().st_mtime_ns if mc_file.is_file() else 0
        except OSError:
            k2 = 0
        key = (str(home), k1, k2)
        if self._home_cache_key == key and self._home_cache_val is not None:
            return self._home_cache_val

        cfg_model = None
        cfg_effort = None
        desktop_plugins = []
        has_node_repl = False
        has_win_elevated = False
        if k1:
            try:
                txt = cfg_file.read_text(encoding='utf-8', errors='replace')
                m = _CFG_MODEL_RE.search(txt)
                if m:
                    cfg_model = m.group(1)
                em = _CFG_EFFORT_RE.search(txt)
                if em and em.group(1) in REASONING_EFFORTS:
                    cfg_effort = em.group(1)
                has_node_repl = bool(_CFG_NODE_REPL_RE.search(txt))
                has_win_elevated = bool(_CFG_WIN_ELEVATED_RE.search(txt))
                for p in _CFG_PLUGIN_RE.findall(txt):
                    if p.endswith('@openai-bundled') or p.endswith('@openai-primary-runtime'):
                        desktop_plugins.append(p)
            except OSError:
                pass

        models = []
        seen = set()
        if k2:
            try:
                mc = json.loads(mc_file.read_text(encoding='utf-8', errors='replace'))
                raw_list = mc.get('models', mc if isinstance(mc, list) else [])
                for row in raw_list:
                    if not isinstance(row, dict) or row.get('visibility') == 'hide':
                        continue
                    mid = row.get('slug') or row.get('id') or ''
                    if not isinstance(mid, str) or not MODEL_ID_RE.fullmatch(mid) or mid in seen:
                        continue
                    seen.add(mid)
                    label = str(row.get('display_name') or mid)[:48]
                    raw_eff = row.get('supported_reasoning_levels') or row.get('reasoning_efforts') or []
                    effs = []
                    for item in raw_eff:
                        ev = item.get('effort') if isinstance(item, dict) else item
                        if ev in REASONING_EFFORTS and ev not in effs:
                            effs.append(ev)
                    models.append({'id': mid, 'label': label, 'efforts': effs or ['low', 'medium', 'high', 'xhigh']})
                    if len(models) >= 16:
                        break
            except (OSError, ValueError, TypeError):
                pass

        default_model = self.model or cfg_model or (models[0]['id'] if models else None)
        if default_model and MODEL_ID_RE.fullmatch(default_model) and default_model not in seen:
            models.insert(0, {'id': default_model, 'label': default_model, 'efforts': ['low', 'medium', 'high', 'xhigh']})

        val = {
            'cfg_model': cfg_model,
            'cfg_effort': cfg_effort,
            'default_model': default_model,
            'desktop_plugins': desktop_plugins,
            'has_node_repl': has_node_repl,
            'has_win_elevated': has_win_elevated,
            'models': models,
        }
        self._home_cache_key = key
        self._home_cache_val = val
        return val

    def model_options(self):
        info = self._inspect_home()
        default_effort = self.reasoning_effort or 'medium'
        return {
            'default_model': info['default_model'],
            'default_effort': default_effort,
            'efforts': ['low', 'medium', 'high', 'xhigh'],
            'available': list(info['models']),
        }

    def _resolve_model(self, model_override):
        if not model_override:
            return self.model
        if not isinstance(model_override, str) or not MODEL_ID_RE.fullmatch(model_override):
            raise ValueError('invalid model identifier')
        info = self._inspect_home()
        allowed = {m['id'] for m in info['models']}
        if info['default_model']:
            allowed.add(info['default_model'])
        if allowed and model_override not in allowed:
            raise ValueError('model not available on this agent')
        return model_override

    def _headless_flags(self, effort):
        flags = []
        if self.slim_desktop_bloat:
            info = self._inspect_home()
            flags += ['-c', 'features.api_key_model_discovery=false', '-c', 'features.apps=false',
                      '-c', 'features.hooks=false', '-c', 'notify=[]']
            if info['has_node_repl']:
                flags += ['-c', 'mcp_servers.node_repl.enabled=false']
            if os.name == 'nt' and info['has_win_elevated'] and not any(str(x).strip().startswith('windows.sandbox=') for x in self.config):
                flags += ['-c', 'windows.sandbox="unelevated"']
            for plugin in info['desktop_plugins']:
                if plugin not in self.keep_plugins:
                    flags += ['-c', f'plugins."{plugin}".enabled=false']
        has_cfg_effort = any(str(x).strip().startswith('model_reasoning_effort=') for x in self.config)
        if effort in REASONING_EFFORTS:
            flags += ['-c', f'model_reasoning_effort="{effort}"']
        elif not has_cfg_effort:
            eff = self.reasoning_effort or 'medium'
            flags += ['-c', f'model_reasoning_effort="{eff}"']
        return flags

    def native_capability(self):
        if self._native_capability is None:
            from .native_codex import probe
            self._native_capability = probe(self)
        return dict(self._native_capability)

    def run_goal(self, objective, **kwargs):
        from .native_codex import run
        return run(self, objective, **kwargs)

    def argv(self, *, work_dir, out_file, schema_file=None, session=None, mode='task', images=(),
             model_override=None, reasoning_effort=None, sandbox_override=None):
        chosen_sandbox = sandbox_override if sandbox_override in SANDBOXES else self.sandbox
        sandbox = 'read-only' if mode == 'review' else chosen_sandbox
        argv = [self.command, 'exec']
        if self.approval_policy:
            argv += ['-c', 'approval_policy=' + self.approval_policy]
        if session:
            # Unquoted: a value that is not TOML is taken as a literal string (codex --help), and no quotes
            # have to survive the cmd.exe hop of an npm codex.cmd on Windows.
            argv += ['resume', session, '-c', 'sandbox_mode=' + sandbox]
        else:
            argv += ['-s', sandbox, '-C', str(work_dir)]
        argv += ['--json', '--skip-git-repo-check', '-o', str(out_file)]
        if mode == 'review':
            argv.append('--ephemeral')
        if schema_file:
            argv += ['--output-schema', str(schema_file)]
        chosen_model = self._resolve_model(model_override)
        if chosen_model:
            argv += ['-m', chosen_model]
        for item in self.config:
            argv += ['-c', item]
        argv += self._headless_flags(reasoning_effort)
        for image in images:
            argv += ['-i', str(image)]
        return argv + ['-']

    def env(self):
        env = dict(os.environ)
        if self.codex_home:
            env['CODEX_HOME'] = self.codex_home
        return env

    def run(self, prompt, *, work_dir, timeout, schema=None, session=None, mode='task',
            images=(), cancel=None, model_override=None, reasoning_effort=None, sandbox_override=None):
        auto_picked = False
        if reasoning_effort == 'auto':
            eff = classify_auto_effort(prompt, has_files=bool(images), allowed=REASONING_EFFORTS)
            auto_picked = True
        elif reasoning_effort in REASONING_EFFORTS:
            eff = reasoning_effort
        else:
            eff = self.reasoning_effort or 'medium'
        chosen_model = self._resolve_model(model_override) or self._inspect_home().get('default_model')
        with tempfile.TemporaryDirectory(prefix='taskd-codex-') as tmp:
            tmp = Path(tmp)
            out_file = tmp / 'last-message.txt'
            schema_file = None
            if schema is not None:
                schema_file = tmp / 'schema.json'
                schema_file.write_text(json.dumps(schema), encoding='utf-8')
            argv = self.argv(work_dir=work_dir, out_file=out_file, schema_file=schema_file,
                             session=session if mode == 'task' else None, mode=mode, images=images,
                             model_override=model_override, reasoning_effort=eff,
                             sandbox_override=sandbox_override)
            usage_box = {}
            if auto_picked:
                usage_box['auto_effort'] = True
            turn_done = [False]
            last_msg = ['']
            resumed = bool(session if mode == 'task' else None)
            r = proc.run(
                argv, stdin_text=prompt, cwd=str(work_dir), env=self.env(), timeout=timeout, cancel=cancel,
                on_stdout_line=lambda line: _parse_codex_event(line, usage_box, resumed=resumed, turn_done=turn_done, last_msg=last_msg),
                done_when=lambda: turn_done[0] and bool(last_msg[0] or (out_file.is_file() and out_file.stat().st_size > 0)),
                done_grace=0.15,
            )
            sid = thread_id(r.stdout) or (session if mode == 'task' else None)
            text = (out_file.read_text(encoding='utf-8', errors='replace').strip() if out_file.exists() else '') or last_msg[0].strip()
        if chosen_model:
            usage_box['model'] = chosen_model
        usage_box['reasoning_effort'] = eff
        if r.ok and text:
            return ExecResult(True, text, sid, duration=r.duration, usage=usage_box or None)
        if r.timed_out:
            error = 'timed out'
        elif r.canceled:
            error = 'canceled'
        elif r.code:
            error = 'exit status %s' % r.code
        else:
            error = 'empty answer'
        return ExecResult(False, text, sid, error, r.duration, r.timed_out, r.canceled, usage=usage_box or None)

    def selftest(self, work_dir):
        schema = {'type': 'object', 'additionalProperties': False, 'required': ['ok'],
                  'properties': {'ok': {'type': 'boolean'}}}
        r = self.run('Do not read or change any files and do not run any commands. Reply with {"ok": true}.',
                     work_dir=work_dir, timeout=90, schema=schema, mode='review', reasoning_effort='low')
        if not r.ok:
            return False, r.error or 'codex exec failed'
        try:
            ok = json.loads(r.text).get('ok') is True
        except ValueError:
            ok = False
        return (True, 'codex answered in %.1fs' % r.duration) if ok else (False, 'unexpected answer: %r' % r.text[:120])

    def describe(self):
        return {'name': self.name, 'caps': dict(self.caps), 'sandbox': self.sandbox,
                'separate_home': bool(self.codex_home)}
