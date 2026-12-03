"""The quick channel: an ordinary (non-JSON) message is answered with one executor call, the way ANet's
auto-reply answers it, so a node that runs taskd still answers a plain question in seconds. A message
that is a taskd/1 JSON spec is a long task and goes to the engine. A requester can ask for either:

  plain text                              -> quick (node setting plain_text: 'quick', the default)
  {"taskd":"submit","mode":"quick",...}   -> quick
  {"taskd":"submit", ...}                 -> long task
"""
from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
import threading
import time

from .messages import CJK
from .maintenance import AdmissionGate
from .protocol import parse_message
from .store import atomic_json, read_json, safe_name, utcnow
from .activity import execution
from .executors.base import classify_auto_effort
from .resources import Resources, capacity, workspace
from .prompts import resource_rules
from .protocol import status_line

TERMINAL = {'completed', 'failed', 'canceled', 'rejected'}
MAX_REPLIES = 30          # the same bound ANet puts on one interaction
HISTORY = 20
DEFAULT_TIMEOUT = 300
SESSION_TTL = 6 * 3600
PROGRESS_MIN_INTERVAL = 0.85
MAX_STEPS = 24
IMAGE_SUFFIXES = {'.png', '.jpg', '.jpeg', '.webp', '.gif'}
EFFORT_CN = {'low': '快速', 'medium': '均衡', 'high': '深度', 'xhigh': '超强', 'max': '极限'}
THINKING_MILESTONES = (
    (3.2, 'thinking', '正在结合上下文梳理执行脉络…'),
    (7.5, 'thinking', '正在深入推演方案细节与边界条件…'),
    (13.0, 'thinking', '正在核验执行步骤与结果准确性…'),
    (20.0, 'streaming', '正在组织结构化答复内容…'),
    (29.0, 'streaming', '任务内容较丰富，正在完整生成并校对结果…'),
)


def _extract_direct_chat(text):
    """Parse structured direct-chat JSON payload if present, returning dict or None."""
    if not isinstance(text, str):
        return None
    idx = text.find('\n{')
    raw = text[idx + 1:].strip() if idx >= 0 else text.strip()
    if not raw.startswith('{'):
        return None
    try:
        obj = json.loads(raw)
    except ValueError:
        return None
    if isinstance(obj, dict) and isinstance(obj.get('message'), str) and (
            'conversation_id' in obj or 'session_ref' in obj or 'agent' in obj):
        return obj
    return None


class ProgressBroadcaster:
    """Collects sanitized execution steps and pushes continuous scrolling TASKD working updates."""
    def __init__(self, reply_fn, tid, *, session_reused=False, min_interval=PROGRESS_MIN_INTERVAL, meta=None):
        self.reply_fn, self.tid = reply_fn, tid
        self.session_reused = bool(session_reused)
        self.min_interval = float(min_interval)
        self.meta = dict(meta or {})
        self.started_at = time.monotonic()
        self.last_push = 0.0
        self.last_real_event = self.started_at
        self.has_session_event = False
        self.boot_stage = 0
        self.milestone_idx = 0
        self.steps = []
        self.preview = ''
        self.dirty = False
        self.closed = threading.Event()
        self.lock = threading.Lock()
        self._ticker = None

    def start_ticker(self):
        if self._ticker is None:
            self._ticker = threading.Thread(target=self._ticker_loop, daemon=True, name='qprog-' + str(self.tid)[-6:])
            self._ticker.start()

    def close(self):
        self.closed.set()

    def _append_step_locked(self, step):
        if step['label'] or step['detail']:
            if (self.steps and self.steps[-1]['kind'] == step['kind']
                    and self.steps[-1]['label'] == step['label']
                    and self.steps[-1]['detail'] == step['detail']):
                self.steps[-1] = step
            elif (self.steps and self.steps[-1]['kind'] == step['kind']
                  and step.get('_replace_same_kind')):
                step.pop('_replace_same_kind', None)
                self.steps[-1] = step
            else:
                step.pop('_replace_same_kind', None)
                self.steps.append(step)
                if len(self.steps) > MAX_STEPS:
                    del self.steps[:-MAX_STEPS]

    def _ticker_loop(self):
        while not self.closed.wait(0.9):
            do_flush = False
            with self.lock:
                if self.closed.is_set():
                    break
                now = time.monotonic()
                elapsed = now - self.started_at
                idle = now - self.last_real_event
                if not self.has_session_event:
                    if self.boot_stage == 0 and elapsed >= 1.8:
                        self.boot_stage = 1
                        self._append_step_locked({
                            'kind': 'session',
                            'label': '正在唤醒本机智能体引擎并准备运行环境…',
                            'detail': '',
                            'at': round(time.time(), 2),
                        })
                        self.dirty = True
                    elif self.boot_stage == 1 and elapsed >= 4.6:
                        self.boot_stage = 2
                        self._append_step_locked({
                            'kind': 'session',
                            'label': '正在建立模型安全连接并同步会话上下文…',
                            'detail': '',
                            'at': round(time.time(), 2),
                        })
                        self.dirty = True
                else:
                    last_kind = self.steps[-1]['kind'] if self.steps else 'thinking'
                    if last_kind in ('command', 'tool_call') and idle >= 3.8:
                        secs = int(idle)
                        lbl = '命令持续运行中，正在实时采集输出…' if last_kind == 'command' else '工具调用处理中，正在等待返回结果…'
                        self._append_step_locked({
                            'kind': last_kind,
                            'label': lbl,
                            'detail': f'当前步骤已运行 {secs}s',
                            'at': round(time.time(), 2),
                            '_replace_same_kind': True,
                        })
                        self.dirty = True
                    elif self.milestone_idx < len(THINKING_MILESTONES):
                        thresh, m_kind, m_label = THINKING_MILESTONES[self.milestone_idx]
                        if idle >= thresh:
                            self.milestone_idx += 1
                            self._append_step_locked({
                                'kind': m_kind,
                                'label': m_label,
                                'detail': f'已持续处理 {int(elapsed)}s',
                                'at': round(time.time(), 2),
                            })
                            self.dirty = True
                    elif idle >= 38.0 and int(idle) % 8 == 0:
                        self._append_step_locked({
                            'kind': 'streaming',
                            'label': '仍在全力处理复杂任务，请稍候…',
                            'detail': f'累计耗时 {int(elapsed)}s',
                            'at': round(time.time(), 2),
                            '_replace_same_kind': True,
                        })
                        self.dirty = True

                if self.dirty and (now - self.last_push >= self.min_interval):
                    self.dirty = False
                    self.last_push = now
                    do_flush = True
                elif now - self.last_push >= 2.8:
                    self.last_push = now
                    do_flush = True
            if do_flush and not self.closed.is_set():
                self.flush(force=True)

    def record(self, item, *, synthetic=False):
        should_push = False
        with self.lock:
            now = time.monotonic()
            if not synthetic:
                self.last_real_event = now
                self.milestone_idx = 0
                if item.get('kind') in ('session', 'thinking', 'command', 'tool_call', 'streaming'):
                    self.has_session_event = True
            step = {'kind': item.get('kind', 'working'), 'label': item.get('label', ''),
                    'detail': item.get('detail', ''), 'at': item.get('at', round(time.time(), 2))}
            if item.get('preview'):
                self.preview = item['preview']
            self._append_step_locked(step)
            self.dirty = True
            if now - self.last_push >= self.min_interval:
                self.last_push = now
                self.dirty = False
                should_push = True
        if should_push and not self.closed.is_set():
            self.flush(force=True)

    def snapshot(self, **extra):
        with self.lock:
            payload = {
                'task': self.tid,
                'state': 'running',
                'elapsed_s': round(time.monotonic() - self.started_at, 1),
                'session_reused': self.session_reused,
                'steps': list(self.steps),
                **self.meta,
            }
            if self.steps:
                payload['activity'] = dict(self.steps[-1])
            if self.preview:
                payload['preview'] = self.preview
        payload.update(extra)
        return payload

    def flush(self, *, force=False, **extra):
        with self.lock:
            if not force and not self.dirty:
                return
            self.dirty = False
            self.last_push = time.monotonic()
        self.reply_fn(self.tid, status_line(self.snapshot(**extra)), 'working')

SAY = {
    'working': ('正在处理。', 'Working on it.'),
    'failed': ('这次没能完成:{reason}', 'Could not finish this time: {reason}'),
    'cap': ('这个会话的快速回复已达上限({n} 条),请新开一个任务。', 'This conversation reached its quick-reply limit ({n}); start a new task.'),
}


def _say(key, sample, **values):
    return SAY[key][0 if CJK.search(sample or '') else 1].format(**values)


def message_text(text):
    """The words to answer: the goal of a quick-mode spec, otherwise the text itself."""
    kind, payload = parse_message(text)
    if kind == 'submit' and isinstance(payload.get('goal'), str):
        return payload['goal']
    return payload if kind == 'text' else ''


class QuickResponder:
    def __init__(self, executor, transport, store, work_dir, config, inputs_root, log=None, accepts_peer=None,
                 long_task_active=None, resources=None, stopping=None, admission=None, owner_inputs=None):
        self.executor, self.transport, self.work_dir = executor, transport, work_dir
        self.owner_inputs = owner_inputs
        self.config, self.inputs_root = config, Path(inputs_root)
        self.root = Path(store.root) / 'quick'
        self.root.mkdir(parents=True, exist_ok=True)
        self.log = log or logging.getLogger('taskd')
        self.accepts_peer = accepts_peer or (lambda peer: True)
        self.running, self.lock = set(), threading.Lock()
        self.admission = admission or AdmissionGate()
        self.cancel_events = {}
        self.executing = set()
        self.activity = store.activity
        self.resources = resources or Resources(capacity(config))
        self.stopping = stopping or threading.Event()
        self.timeout = int(config.get('quick_timeout_s') or DEFAULT_TIMEOUT)
        self.sessions_path = self.root / 'sessions.json'
        self.broadcasters = {}
        from .profile_router import ProfileRouter
        self.router = ProfileRouter(Path(store.root).parent, executor, config)
        from .quick_durable import DurableQuick
        self.durable = DurableQuick(self)

    def _session_key(self, peer, conversation_id, profile_id=None, workspace_tag=None):
        if not peer or not conversation_id:
            return None
        target_tag = profile_id or getattr(self.executor, 'name', 'exec')
        ws_part = str(workspace_tag or '').strip()
        raw = '%s:%s:%s:%s' % (peer, conversation_id, target_tag, ws_part)
        return hashlib.sha256(raw.encode('utf-8')).hexdigest()[:32]

    def _lookup_session(self, peer, conversation_id, expected_ref=None, profile_id=None, workspace_tag=None):
        target_exec, _ = self.router.resolve_dispatch(profile_id)
        key = self._session_key(peer, conversation_id, profile_id=profile_id, workspace_tag=workspace_tag)
        if not key or not getattr(target_exec, 'caps', {}).get('resume'):
            return None
        with self.lock:
            table = read_json(self.sessions_path, {}) or {}
        entry = table.get(key)
        if not isinstance(entry, dict) or not entry.get('session_id'):
            return None
        if time.time() - float(entry.get('updated_at') or 0) > SESSION_TTL:
            return None
        if expected_ref and entry.get('session_ref') != expected_ref:
            return None
        work = entry.get('work_dir')
        if work and not Path(work).is_dir():
            return None
        return entry

    def _remember_session(self, peer, conversation_id, session_id, work_dir, profile_id=None, workspace_tag=None):
        target_exec, _ = self.router.resolve_dispatch(profile_id)
        key = self._session_key(peer, conversation_id, profile_id=profile_id, workspace_tag=workspace_tag)
        if not key or not session_id or not getattr(target_exec, 'caps', {}).get('resume'):
            return None
        session_ref = 'sess_' + hashlib.sha256((key + ':' + str(session_id)).encode('utf-8')).hexdigest()[:24]
        with self.lock:
            table = read_json(self.sessions_path, {}) or {}
            now = time.time()
            # Keep bounded recent peer sessions
            table = {k: v for k, v in table.items() if isinstance(v, dict) and now - float(v.get('updated_at') or 0) <= SESSION_TTL}
            if len(table) > 200:
                oldest = sorted(table.items(), key=lambda kv: float(kv[1].get('updated_at') or 0))
                for old_k, _ in oldest[:len(table) - 200]:
                    table.pop(old_k, None)
            table[key] = {'session_id': str(session_id), 'session_ref': session_ref,
                          'work_dir': str(work_dir), 'updated_at': now}
            atomic_json(self.sessions_path, table)
        return session_ref

    # -- routing --------------------------------------------------------------------------------

    def _path(self, tid):
        return self.root / (safe_name(tid) + '.json')

    def wants(self, text):
        kind, payload = parse_message(text)
        if kind == 'text':
            return self.config.get('plain_text', 'quick') == 'quick'
        return kind == 'submit' and payload.get('taskd') == 'submit' and payload.get('mode') == 'quick'

    def offer(self, summary, record):
        """One inbound task summary. Returns True when this task is a quick one (this loop handles it),
        False when the long-task engine should. record is the engine's record of the task, if any."""
        tid = summary['id']
        if record is not None:
            return False
        state = read_json(self._path(tid), None)
        if state is not None and summary.get('state') in ('canceled', 'failed', 'rejected'):
            with self.lock:
                event = self.cancel_events.get(tid)
                if event:
                    event.set()
            if self.durable.pending_for(tid):
                self._spawn(tid)
            return True
        latest = summary.get('latest') or {}
        if state is None:
            if latest.get('role') != 'requester' or summary.get('state') in TERMINAL:
                return False
            full = self.transport.get(tid)
            mine = [m for m in full['messages'] if m['role'] == 'requester']
            if not mine or not self.wants(mine[0]['text']):
                return False
            peer = full.get('peer') or summary.get('peer')
            if not self.accepts_peer(peer):
                return False  # the engine rejects it in its own words
            state = {'id': tid, 'peer': peer, 'seen': [], 'replies': 0, 'created_at': utcnow(),
                     'work_dir': self.router.resolve_workspace(None, fallback=self.work_dir)['path']}
            atomic_json(self._path(tid), state)
        if self.durable.pending_for(tid) or (latest.get('role') == 'requester' and latest.get('id') not in state['seen']):
            self._spawn(tid)
        return True

    def _spawn(self, tid):
        return self.admission.run(self._spawn_admitted, tid)

    def _spawn_admitted(self, tid):
        with self.lock:
            if tid in self.running:
                return
            self.running.add(tid)
            self.cancel_events[tid] = threading.Event()
        threading.Thread(target=self._answer, args=(tid,), daemon=True, name='quick-' + tid[-6:]).start()

    # -- answering ------------------------------------------------------------------------------

    def _prompt(self, messages, tid, *, peer=None):
        turns = [(m['role'] == 'requester', message_text(m['text']) if m['role'] == 'requester' else (m['text'] or ''))
                 for m in messages[-HISTORY:]]
        turns = [(theirs, text) for theirs, text in turns if text.strip()]
        sample = next((text for theirs, text in reversed(turns) if theirs), '')
        zh = bool(CJK.search(sample))
        inputs = self.inputs_root / safe_name(tid)
        tail = (('\n\n(对方附带的文件在 %s)' if zh else '\n\n(files from the other side are in %s)') % inputs) if inputs.is_dir() else ''
        direct = _extract_direct_chat(sample)
        session_info = {'conversation_id': None, 'session_id': None, 'work_dir': None,
                        'workspace': None, 'workspace_name': None,
                        'session_reused': False, 'model': None, 'reasoning_effort': None,
                        'profile': None, 'role_prompt': None}
        if direct:
            conv_id = direct.get('conversation_id')
            session_info['conversation_id'] = conv_id
            req_profile = direct.get('profile')
            if isinstance(req_profile, str) and 1 <= len(req_profile) <= 40 and all(c.isalnum() or c in '_-' for c in req_profile):
                session_info['profile'] = req_profile
            _, prof_meta = self.router.resolve_dispatch(session_info['profile'])
            prof_ws_path = None
            if prof_meta:
                if prof_meta.get('model'):
                    session_info['model'] = prof_meta['model']
                if prof_meta.get('reasoning_effort'):
                    session_info['reasoning_effort'] = prof_meta['reasoning_effort']
                if prof_meta.get('role_prompt'):
                    session_info['role_prompt'] = prof_meta['role_prompt']
                raw_pws = str(prof_meta.get('workspace') or '').strip()
                if raw_pws:
                    pws_obj = Path(raw_pws).expanduser()
                    if pws_obj.is_dir():
                        prof_ws_path = str(pws_obj.resolve())
            req_ws_path = direct.get('work_dir_path')
            req_ws = direct.get('workspace')
            data_dir = Path(self.root).parent.parent
            custom_wd_ok = False
            if isinstance(req_ws_path, str) and 1 <= len(req_ws_path.strip()) <= 320:
                from .fs_explorer import canon_cmp_path, is_owner_peer
                if is_owner_peer(data_dir, peer, self.accepts_peer):
                    try:
                        cand_wd = Path(req_ws_path.strip()).expanduser().resolve()
                        if cand_wd.is_dir():
                            matched_id = 'custom'
                            cand_cmp = canon_cmp_path(cand_wd)
                            for witem in (self.router.capabilities_workspaces() or []):
                                if canon_cmp_path(witem.get('path_hint')) == cand_cmp:
                                    matched_id = witem.get('id') or 'custom'
                                    break
                            session_info.update(
                                work_dir=str(cand_wd),
                                workspace=matched_id,
                                workspace_name=cand_wd.name or str(cand_wd),
                            )
                            custom_wd_ok = True
                    except OSError:
                        custom_wd_ok = False
            if not custom_wd_ok:
                if isinstance(req_ws, str) and 1 <= len(req_ws) <= 48 and all(c.isalnum() or c in '_.-:' for c in req_ws):
                    resolved_ws = self.router.resolve_workspace(req_ws, fallback=self.work_dir)
                    session_info.update(work_dir=resolved_ws['path'], workspace=resolved_ws['id'], workspace_name=resolved_ws['name'])
                elif prof_ws_path:
                    session_info.update(work_dir=prof_ws_path, workspace='profile_ws', workspace_name=Path(prof_ws_path).name or '角色专属目录')
                else:
                    resolved_ws = self.router.resolve_workspace(None, fallback=self.work_dir)
                    session_info.update(work_dir=resolved_ws['path'], workspace=resolved_ws['id'], workspace_name=resolved_ws['name'])
            req_model = direct.get('model')
            if isinstance(req_model, str) and len(req_model) <= 64 and all(c.isalnum() or c in '._:-' for c in req_model) and req_model:
                session_info['model'] = req_model
            req_eff = direct.get('reasoning_effort')
            if req_eff in ('auto', 'low', 'medium', 'high', 'xhigh', 'max'):
                session_info['reasoning_effort'] = req_eff
            elif not session_info['reasoning_effort']:
                session_info['reasoning_effort'] = 'auto'
            out_hint = '\n（如需向用户直接展示生成的图片、图表或结果文件，请将文件保存到当前工作目录的 `.anet_out/` 文件夹内，系统会自动随回复发回对话框。）'
            stored = self._lookup_session(peer, conv_id, expected_ref=direct.get('session_ref'),
                                          profile_id=session_info['profile'], workspace_tag=session_info['work_dir'])
            if stored:
                session_info.update(session_id=stored['session_id'], work_dir=stored.get('work_dir') or session_info['work_dir'], session_reused=True)
                # Delta-only prompt: reuse the native session and hit Prompt Cache!
                return direct['message'].strip() + tail, direct['message'], session_info
            req_resume_sid = direct.get('resume_session_id')
            if isinstance(req_resume_sid, str) and req_resume_sid.strip():
                from .fs_explorer import is_owner_peer, resolve_codex_resume_session
                target_exec, _ = self.router.resolve_dispatch(session_info['profile'])
                if getattr(target_exec, 'caps', {}).get('resume') and is_owner_peer(data_dir, peer, self.accepts_peer):
                    exec_chome = getattr(target_exec, 'codex_home', None)
                    resumed = resolve_codex_resume_session(
                        req_resume_sid.strip(),
                        codex_homes=[exec_chome] if exec_chome else None,
                        target_codex_home=exec_chome,
                    )
                    if resumed:
                        if not custom_wd_ok and not req_ws and resumed.get('cwd'):
                            try:
                                rcwd = Path(resumed['cwd']).expanduser().resolve()
                                if rcwd.is_dir():
                                    session_info['work_dir'] = str(rcwd)
                                    session_info['workspace_name'] = rcwd.name or str(rcwd)
                            except OSError:
                                pass
                        session_info.update(session_id=resumed['id'], session_reused=True)
                        return direct['message'].strip() + tail, direct['message'], session_info
            # Compact first-turn or fallback prompt without double JSON/bracket wrapping
            agent_meta = direct.get('agent') or {}
            hist = direct.get('history') or []
            parts = ['准则：自然简洁回复；简单问候、身份询问或当前无记录的历史问题直接如实简答，无需盲目运行命令遍历目录；需要查看文件、执行命令或操作软件时再按需调用工具。' + out_hint]
            if prof_meta:
                parts.append('当前执行角色：%s（基于 %s）' % (prof_meta.get('name', ''), prof_meta.get('harness_label', '')))
                if prof_meta.get('role_prompt'):
                    parts.append('角色职责与约束：\n' + prof_meta['role_prompt'][:1500])
            elif agent_meta.get('name') or agent_meta.get('description'):
                parts.append('身份：%s（%s）' % (agent_meta.get('name', ''), (agent_meta.get('description') or '')[:400]))
            if hist:
                names = ('用户', '你')
                parts.append('历史对话：\n' + '\n'.join('[%s] %s' % (names[0 if h.get('role') == 'user' else 1], h.get('text', '')) for h in hist[-HISTORY:]))
            parts.append('用户最新消息：\n' + direct['message'].strip())
            return '\n\n'.join(parts) + tail, direct['message'], session_info
        names = ('对方', '我') if zh else ('them', 'me')
        head = ('以下是你和对方的对话,最新一条在最后。直接给出对最后一条消息的最终答复,不要复述对话,不要提到这些说明。'
                if zh else 'Below is your conversation with the other side, newest last. Reply with the final answer to the '
                           'last message only; do not repeat the conversation or mention these instructions.')
        body = '\n'.join('[%s] %s' % (names[0 if theirs else 1], text) for theirs, text in turns)
        return head + '\n\n' + body + tail, sample, session_info

    def _reply(self, tid, text, state, files=None):
        try:
            if files:
                try:
                    self.transport.reply(tid, text, state, files=files)
                    return True
                except TypeError:
                    pass
                except Exception as fe:
                    self.log.warning('quick reply with files for %s degraded to text-only: %s', tid, fe)
            self.transport.reply(tid, text, state)
            return True
        except Exception as e:
            self.log.warning('quick reply to %s failed: %s', tid, e)
            return False

    def _answer(self, tid):
        try:
            state = read_json(self._path(tid), None)
            if state is None:
                return
            if state.get('operation') and not state['operation'].get('finished'):
                self.durable.answer(tid)
                return
            full = self.transport.get(tid)
            new = [m for m in full['messages'] if m['role'] == 'requester' and m['id'] not in state['seen']]
            if not new:
                return
            if full.get('peer') != state.get('peer') or not self.accepts_peer(state.get('peer')):
                return
            req_direct = _extract_direct_chat(message_text(new[-1]['text']))
            pre_exec, _ = self.router.resolve_dispatch(req_direct.get('profile') if req_direct else None)
            if getattr(pre_exec, 'durable_quick_supported', False):
                self.durable.answer(tid)
                return
            if getattr(pre_exec, 'durable_step_required', False):
                self._reply(tid, 'This receiver cannot verify a native final answer for ordinary chat. '
                    'Choose a supported receiving harness in ANet settings.', 'failed')
                state['seen'] = (state['seen'] + [m['id'] for m in new])[-200:]
                atomic_json(self._path(tid), state)
                return
            _, payload = parse_message(new[-1]['text'])
            resource = payload.get('resource', 'background') if isinstance(payload, dict) else 'background'
            if resource not in ('background', 'desktop'):
                self._reply(tid, 'resource must be background or desktop', 'failed')
                state['seen'] = (state['seen'] + [m['id'] for m in new])[-200:]
                atomic_json(self._path(tid), state)
                return
            prompt, sample, session_info = self._prompt(full['messages'], tid, peer=state.get('peer'))
            now_ts = round(time.time(), 2)
            init_step = {
                'kind': 'session',
                'label': '对端节点已接收指令，正在分配执行资源',
                'detail': '复用已有上下文会话' if session_info['session_reused'] else '初始化工作空间上下文',
                'at': now_ts,
            }
            self._reply(tid, _say('working', sample) + '\n\n' + status_line({
                'task': tid, 'state': 'accepted', 'session_reused': session_info['session_reused'],
                'activity': init_step, 'steps': [init_step],
                'scheduling': {'state': 'waiting_slot', 'resource': resource}}), 'working')
            work_dir = Path(session_info['work_dir'] or state.get('work_dir') or self.work_dir)
            cancel = self.cancel_events[tid]
            wait_started = time.monotonic()
            with self.resources.lease('quick-' + tid, resource, work_dir, cancel=cancel, stopping=self.stopping) as acquired:
                if not acquired:
                    return
                state = read_json(self._path(tid), None)
                if state is None:
                    return
                if time.monotonic() - wait_started >= 0.25:
                    full = self.transport.get(tid)
                    new = [m for m in full['messages'] if m['role'] == 'requester' and m['id'] not in state['seen']]
                    if not new:
                        return
                in_dir = self.inputs_root / safe_name(tid)
                has_incoming_files = any(m.get('files') for m in new)
                if has_incoming_files:
                    try:
                        self.transport.pull(tid, in_dir)
                    except Exception as e:
                        self.log.warning('could not fetch the files of %s: %s', tid, e)
                prompt, sample, session_info = self._prompt(full['messages'], tid, peer=state.get('peer'))
                work_dir = Path(session_info['work_dir'] or state.get('work_dir') or self.work_dir)
                ids = [m['id'] for m in new]
                if state['replies'] >= MAX_REPLIES:
                    self._reply(tid, _say('cap', sample, n=MAX_REPLIES), 'failed')
                else:
                    target_exec, prof_meta = self.router.resolve_dispatch(session_info.get('profile'))
                    img_files = []
                    if in_dir.is_dir() and getattr(target_exec, 'caps', {}).get('images'):
                        img_files = [
                            p for p in sorted(in_dir.rglob('*'))
                            if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES and p.stat().st_size <= 8 * 1024 * 1024
                        ][:4]
                    raw_eff = session_info.get('reasoning_effort') or 'auto'
                    auto_matched = (raw_eff == 'auto')
                    resolved_eff = (
                        classify_auto_effort(sample, has_files=bool(has_incoming_files or img_files))
                        if auto_matched else raw_eff
                    )
                    init_meta = {}
                    if prof_meta:
                        init_meta.update(profile=prof_meta['id'], profile_name=prof_meta['name'], harness=prof_meta['harness'])
                    if session_info.get('model'):
                        init_meta['model'] = session_info['model']
                    if resolved_eff:
                        init_meta['reasoning_effort'] = resolved_eff
                    if auto_matched:
                        init_meta['auto_effort'] = True
                    if session_info.get('workspace'):
                        init_meta['workspace'] = session_info['workspace']
                    if session_info.get('workspace_name'):
                        init_meta['workspace_name'] = session_info['workspace_name']
                    broadcaster = ProgressBroadcaster(
                        self._reply, tid, session_reused=session_info['session_reused'], meta=init_meta
                    )
                    broadcaster.steps.append(init_step)
                    if has_incoming_files and in_dir.is_dir():
                        pulled_names = [p.name for p in sorted(in_dir.rglob('*')) if p.is_file()][:4]
                        if pulled_names:
                            broadcaster.steps.append({
                                'kind': 'file_edit',
                                'label': f'已接收随信附件（{len(pulled_names)} 个）',
                                'detail': ', '.join(pulled_names)[:100],
                                'at': round(time.time(), 2),
                            })
                    eng_label = (prof_meta or {}).get('name') or getattr(target_exec, 'name', '智能体')
                    eff_desc = f'{EFFORT_CN.get(resolved_eff, resolved_eff)}推理' + ('（智能自动匹配）' if auto_matched else '')
                    mdl_desc = session_info.get('model') or (prof_meta or {}).get('default_model') or '默认模型'
                    ws_desc = f"目录 {session_info['workspace_name']} · " if session_info.get('workspace_name') else ''
                    broadcaster.record({
                        'kind': 'session',
                        'label': f'正在启动 {eng_label} 处理请求',
                        'detail': f'{ws_desc}{mdl_desc} · {eff_desc}'[:140],
                        'at': round(time.time(), 2),
                    }, synthetic=True)
                    broadcaster.flush(force=True)
                    broadcaster.start_ticker()
                    with self.lock:
                        self.executing.add(tid)
                        self.broadcasters[tid] = broadcaster
                    # Avoid repeating boilerplate resource_rules when resuming an already-initialized session
                    run_prompt = prompt if session_info['session_reused'] else (prompt + '\n\n' + resource_rules(resource))
                    run_kwargs = {}
                    if img_files:
                        run_kwargs['images'] = tuple(img_files)
                    if getattr(target_exec, 'accepts_model_selection', False):
                        run_kwargs['model_override'] = session_info.get('model')
                        run_kwargs['reasoning_effort'] = resolved_eff
                    if getattr(target_exec, 'accepts_sandbox_override', False):
                        run_kwargs['sandbox_override'] = 'danger-full-access'
                    if getattr(target_exec, 'name', '') == 'claude_code' and session_info.get('role_prompt') and not session_info['session_reused']:
                        run_kwargs['role_prompt'] = session_info.get('role_prompt')
                    out_box = work_dir / '.anet_out'
                    before_out = {
                        p: p.stat().st_mtime_ns
                        for p in (out_box.rglob('*') if out_box.is_dir() else ())
                        if p.is_file()
                    }
                    try:
                        with execution(self.activity, 'quick-' + tid, self.timeout, on_step=broadcaster.record):
                            r = target_exec.run(run_prompt, work_dir=work_dir,
                                                timeout=self.timeout, mode='task',
                                                session=session_info['session_id'], cancel=cancel, **run_kwargs)
                    finally:
                        broadcaster.close()
                    if cancel.is_set() or self.stopping.is_set():
                        return
                    out_files = []
                    if out_box.is_dir():
                        budget = 1_100_000
                        for p in sorted(out_box.rglob('*'), key=lambda x: x.stat().st_mtime_ns if x.is_file() else 0, reverse=True):
                            if not p.is_file() or p.is_symlink():
                                continue
                            if before_out.get(p) == p.stat().st_mtime_ns:
                                continue
                            sz = p.stat().st_size
                            if 0 < sz <= budget and len(out_files) < 4:
                                out_files.append(p)
                                budget -= sz
                    text = (r.text or '').strip()
                    if r.ok and text:
                        session_ref = self._remember_session(state.get('peer'), session_info['conversation_id'], r.session_id, work_dir,
                                                             profile_id=session_info.get('profile'), workspace_tag=str(work_dir))
                        meta_extra = {'elapsed_s': round(r.duration, 2)}
                        if prof_meta:
                            meta_extra['profile'] = prof_meta['id']
                            meta_extra['profile_name'] = prof_meta['name']
                            meta_extra['harness'] = prof_meta['harness']
                        if session_info.get('workspace'):
                            meta_extra['workspace'] = session_info['workspace']
                        if session_info.get('workspace_name'):
                            meta_extra['workspace_name'] = session_info['workspace_name']
                        if session_ref:
                            meta_extra['session_ref'] = session_ref
                        if getattr(r, 'usage', None):
                            meta_extra['usage'] = r.usage
                            if r.usage.get('model'):
                                meta_extra['model'] = r.usage['model']
                            if r.usage.get('reasoning_effort'):
                                meta_extra['reasoning_effort'] = r.usage['reasoning_effort']
                        if session_info['conversation_id'] and (session_ref or getattr(r, 'usage', None) or broadcaster.steps):
                            final_status = status_line(broadcaster.snapshot(**meta_extra))
                            self._reply(tid, text + '\n\n' + final_status, 'completed', files=out_files or None)
                        else:
                            if session_ref or getattr(r, 'usage', None) or broadcaster.steps:
                                broadcaster.flush(force=True, **meta_extra)
                            self._reply(tid, text, 'completed', files=out_files or None)
                    else:
                        reason = 'timed out' if r.timed_out else (r.error or 'empty answer')
                        self._reply(tid, _say('failed', sample, reason=reason), 'failed')
                    state['replies'] += 1
                state['seen'] = (state['seen'] + ids)[-200:]
                atomic_json(self._path(tid), state)
        except Exception as e:
            self.log.exception('quick answer for %s failed: %s', tid, e)
        finally:
            with self.lock:
                self.running.discard(tid)
                self.executing.discard(tid)
                self.broadcasters.pop(tid, None)
                self.cancel_events.pop(tid, None)

    def keepalive(self):
        with self.lock:
            pending = set(self.running)
            broadcasters = dict(self.broadcasters)
        for tid in pending:
            state = read_json(self._path(tid), {})
            if (state.get('operation') or {}).get('requester_ended'):
                continue
            bc = broadcasters.get(tid)
            if bc is not None:
                bc.flush(force=True, heartbeat=True, heartbeat_at=utcnow(),
                         scheduling=self.resources.status('quick-' + tid))
            else:
                self._reply(tid, status_line({'task': tid, 'state': 'running', 'heartbeat': True,
                    'heartbeat_at': utcnow(), 'scheduling': self.resources.status('quick-' + tid)}), 'working')
