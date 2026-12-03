"""Claude Code CLI streaming executor for multi-agent and Role Profile dispatch.

Uses `claude -p --output-format stream-json --verbose --no-chrome` with native
`--resume`, `--model`, `--effort`, and `--append-system-prompt`, plus instant
completion reaping via `proc.run(..., done_when=..., done_grace=0.15)`.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil

from ..activity import emit_step
from ..platform import proc
from .base import ExecResult, Executor, classify_auto_effort

EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')
MODEL_ID_RE = re.compile(r'^[A-Za-z0-9._:-]{1,64}$')


def _parse_claude_event(line, usage_box, *, resumed=False, result_done=None, last_msg=None, sid_box=None):
    if not line or not line.startswith('{'):
        return
    try:
        ev = json.loads(line)
    except ValueError:
        return
    if not isinstance(ev, dict):
        return
    etype = ev.get('type')
    if isinstance(ev.get('session_id'), str) and sid_box is not None and not sid_box[0]:
        sid_box[0] = ev['session_id']
    if etype == 'system' and ev.get('subtype') == 'init':
        emit_step('session', '已复用上下文会话' if resumed else '已建立执行会话')
        return
    if etype == 'assistant':
        msg = ev.get('message') if isinstance(ev.get('message'), dict) else {}
        for block in (msg.get('content') or []):
            if not isinstance(block, dict):
                continue
            btype = block.get('type')
            if btype == 'thinking':
                thought = str(block.get('thinking') or '').strip()
                first = thought.splitlines()[0][:100] if thought else ''
                emit_step('thinking', '正在思考推理', first)
            elif btype == 'tool_use':
                name = str(block.get('name') or 'tool')
                inp = block.get('input') if isinstance(block.get('input'), dict) else {}
                detail = str(inp.get('command') or inp.get('file_path') or inp.get('path') or inp.get('pattern') or '')[:100]
                emit_step('tool_call', '正在调用工具', f'{name} {detail}'.strip())
            elif btype == 'text':
                txt = str(block.get('text') or '').strip()
                if txt:
                    if last_msg is not None:
                        last_msg[0] = txt
                    emit_step('streaming', '正在整理回复', preview=txt[-360:])
        return
    if etype == 'result':
        res_text = ev.get('result')
        if isinstance(res_text, str) and res_text.strip() and last_msg is not None:
            last_msg[0] = res_text.strip()
        u = ev.get('usage') if isinstance(ev.get('usage'), dict) else {}
        inp_tok = int(u.get('input_tokens') or 0) + int(u.get('cache_creation_input_tokens') or 0) + int(u.get('cache_read_input_tokens') or 0)
        cached_tok = int(u.get('cache_read_input_tokens') or 0)
        out_tok = int(u.get('output_tokens') or 0)
        if inp_tok or out_tok:
            usage_box['input_tokens'] = inp_tok
            usage_box['cached_input_tokens'] = cached_tok
            usage_box['output_tokens'] = out_tok
        if ev.get('is_error') is True:
            usage_box['is_error'] = True
        if result_done is not None:
            result_done[0] = True


class ClaudeCliExecutor(Executor):
    name = 'claude_code'
    platforms = ('any',)
    caps = {'resume': True, 'assign_session': False, 'schema': True, 'images': False}
    accepts_model_selection = True

    def __init__(self, command=None, *, permission_mode='bypassPermissions', model=None, reasoning_effort=None):
        self.command = command or shutil.which('claude') or 'claude'
        self.permission_mode = (
            permission_mode if permission_mode in ('default', 'acceptEdits', 'bypassPermissions')
            else 'bypassPermissions'
        )
        self.model = model
        self.reasoning_effort = reasoning_effort if reasoning_effort in EFFORTS else None

    def model_options(self):
        avail = [
            {'id': 'claude-sonnet-4-6', 'label': 'claude-sonnet-4-6 (均衡推荐)', 'efforts': ['low', 'medium', 'high']},
            {'id': 'claude-opus-4-6', 'label': 'claude-opus-4-6 (深度架构)', 'efforts': ['low', 'medium', 'high']},
            {'id': 'claude-haiku-4-5', 'label': 'claude-haiku-4-5 (极速轻量)', 'efforts': ['low', 'medium']},
        ]
        return {
            'default_model': self.model or 'claude-sonnet-4-6',
            'default_effort': self.reasoning_effort or 'medium',
            'efforts': ['low', 'medium', 'high'],
            'available': avail,
        }

    def run(self, prompt, *, work_dir, timeout, schema=None, session=None, mode='task',
            images=(), cancel=None, model_override=None, reasoning_effort=None, role_prompt=None):
        chosen_model = None
        cand_model = model_override or self.model
        if cand_model and isinstance(cand_model, str) and MODEL_ID_RE.fullmatch(cand_model):
            chosen_model = cand_model
        auto_picked = False
        if reasoning_effort == 'auto':
            eff = classify_auto_effort(prompt, has_files=bool(images), allowed=('low', 'medium', 'high'))
            auto_picked = True
        elif reasoning_effort in EFFORTS:
            eff = reasoning_effort
        else:
            eff = self.reasoning_effort or 'medium'

        argv = [
            self.command,
            '-p',
            '--output-format', 'stream-json',
            '--verbose',
            '--no-chrome',
            '--permission-mode', 'default' if mode == 'review' else self.permission_mode,
        ]
        resumed = bool(session and mode == 'task')
        if resumed:
            argv += ['--resume', str(session)]
        elif role_prompt and isinstance(role_prompt, str) and role_prompt.strip():
            argv += ['--append-system-prompt', role_prompt.strip()[:2000]]
        if chosen_model:
            argv += ['--model', chosen_model]
        if eff in EFFORTS:
            argv += ['--effort', eff]
        if schema is not None:
            argv += ['--json-schema', json.dumps(schema, ensure_ascii=False)]

        usage_box = {}
        if auto_picked:
            usage_box['auto_effort'] = True
        result_done = [False]
        last_msg = ['']
        sid_box = [session if resumed else None]

        env = dict(os.environ)
        r = proc.run(
            argv,
            stdin_text=prompt,
            cwd=str(work_dir),
            env=env,
            timeout=timeout,
            cancel=cancel,
            on_stdout_line=lambda ln: _parse_claude_event(
                ln, usage_box, resumed=resumed, result_done=result_done, last_msg=last_msg, sid_box=sid_box
            ),
            done_when=lambda: result_done[0] and bool(last_msg[0]),
            done_grace=0.15,
        )
        sid = sid_box[0]
        text = last_msg[0].strip()
        if chosen_model:
            usage_box['model'] = chosen_model
        usage_box['reasoning_effort'] = eff
        is_err = usage_box.pop('is_error', False)
        if r.ok and not is_err and text:
            return ExecResult(True, text, sid, duration=r.duration, usage=usage_box or None)
        if r.timed_out:
            error = 'timed out'
        elif r.canceled:
            error = 'canceled'
        elif is_err:
            error = 'claude reported error'
        elif r.code:
            error = 'exit status %s' % r.code
        else:
            error = 'empty answer'
        return ExecResult(False, text, sid, error, r.duration, r.timed_out, r.canceled, usage=usage_box or None)

    def selftest(self, work_dir):
        r = self.run(
            'Do not read or change any files and do not run any commands. Reply with OK.',
            work_dir=work_dir, timeout=60, mode='review', reasoning_effort='low',
        )
        return (True, 'claude answered in %.1fs' % r.duration) if r.ok else (False, r.error or 'claude failed')

    def describe(self):
        return {'name': self.name, 'caps': dict(self.caps), 'permission_mode': self.permission_mode}
