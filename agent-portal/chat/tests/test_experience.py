"""End-to-end tests for A2A UX upgrades: live transparency, native session reuse, queueing, cancel, SSE, and fast transport."""
import http.client
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
import uuid

CHAT_DIR = Path(__file__).resolve().parents[1]
PORTAL_DIR = CHAT_DIR.parent
CLI_DIR = PORTAL_DIR.parent / 'client' / 'cli'
TASKD_DIR = CLI_DIR / 'taskd_app'
for p in (str(CHAT_DIR), str(PORTAL_DIR), str(CLI_DIR), str(TASKD_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import test_chat as fixtures
from chat_service import Service, ChatError, taskd_status
from chat_server import make_handler
from taskd.activity import Activity, emit_step, sanitize_detail
from taskd.executors.base import ExecResult, Executor
from taskd.executors.codex import _parse_codex_event
from taskd.platform import proc
from taskd.quick import QuickResponder
from taskd.resources import Resources
from taskd.transports.anet import AnetTransport


class MemoryAnetTransport:
    """In-memory ANet bridge linking chat_service.Service and taskd.QuickResponder."""
    def __init__(self):
        self.tasks = {}
        self.lock = threading.Lock()
        self.get_calls = 0

    def create_task(self, peer, source_aid, text):
        tid = 'ix_' + uuid.uuid4().hex
        mid = 'req_' + uuid.uuid4().hex[:12]
        with self.lock:
            self.tasks[tid] = {
                'id': tid,
                'peer': source_aid,
                'target': peer,
                'state': 'submitted',
                'messages': [{'id': mid, 'role': 'requester', 'text': text, 'files': []}],
            }
        return tid

    def add_requester_message(self, tid, text):
        mid = 'req_' + uuid.uuid4().hex[:12]
        with self.lock:
            t = self.tasks[tid]
            t['messages'].append({'id': mid, 'role': 'requester', 'text': text, 'files': []})

    def get(self, tid, history=100):
        with self.lock:
            self.get_calls += 1
            t = self.tasks[tid]
            return {'id': t['id'], 'peer': t['peer'], 'state': t['state'],
                    'messages': [dict(m) for m in t['messages'][-history:]]}

    def reply(self, tid, text, state, files=None):
        mid = 'prov_' + uuid.uuid4().hex[:12]
        with self.lock:
            t = self.tasks[tid]
            t['state'] = state
            t['messages'].append({'id': mid, 'role': 'provider', 'text': text, 'files': []})
        return {'ok': True}

    def thread_view(self, tid):
        with self.lock:
            t = self.tasks[tid]
            msgs = []
            for m in t['messages']:
                sender = 'me' if m['role'] == 'requester' else 'them'
                msgs.append({'msg_id': m['id'], 'from': sender, 'body': m['text']})
            return {
                'interaction_id': tid,
                'role': 'outbound',
                'peer': t['target'],
                'state': t['state'],
                'metadata': {'anet.receipt_verified': 'verified'} if t['state'] == 'completed' else {},
                'messages': msgs,
            }


class ResumableMockExecutor(Executor):
    """Simulates a coding agent with native session resume, live step events, and token usage."""
    name = 'codex'
    caps = {'resume': True, 'assign_session': False, 'schema': True, 'images': False}

    def __init__(self):
        self.calls = []
        self.sessions = {}

    def run(self, prompt, *, work_dir, timeout, schema=None, session=None, mode='task', images=(), cancel=None):
        reused = bool(session and session in self.sessions)
        sid = session if reused else 'thr_' + uuid.uuid4().hex[:12]
        self.sessions.setdefault(sid, []).append(prompt)
        self.calls.append({'prompt': prompt, 'session': session, 'reused': reused, 'work_dir': str(work_dir)})

        emit_step('thinking', '正在分析任务', '检查工作区')
        emit_step('tool_call', '正在调用工具', 'read_file /Users/alice/secret/repo/engine.py sk-1234567890abcdef')
        emit_step('command', '正在执行命令', 'python3 -m unittest')
        emit_step('streaming', '正在整理回复', preview='已完成检查，准备返回结果…')

        turn_num = len(self.sessions[sid])
        # Realistic token accounting: reused session hits prompt cache with small delta input
        in_tokens = 2800 if not reused else 320 + len(prompt) // 2
        cached = 0 if not reused else int(in_tokens * 0.85)
        return ExecResult(
            True,
            text=f'第 {turn_num} 轮回复（session={sid}, reused={reused}）',
            session_id=sid,
            duration=0.12,
            usage={'input_tokens': in_tokens, 'cached_input_tokens': cached, 'output_tokens': 90},
        )


class DummyStore:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.activity = Activity(self.root)


class ExperienceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.portal = fixtures.Portal(self.root)
        fixtures.Node.sends = []
        fixtures.Node.threads = {}
        fixtures.Node.fail = False

    def tearDown(self):
        self.tmp.cleanup()

    def test_end_to_end_session_reuse_transparency_and_token_reduction(self):
        """Full A2A loop: Portal Chat Service <-> MemoryAnetTransport <-> taskd QuickResponder <-> ResumableExecutor."""
        bridge = MemoryAnetTransport()
        store = DummyStore(self.root / 'taskd-store')
        work_root = self.root / 'work'
        work_root.mkdir()
        executor = ResumableMockExecutor()
        quick = QuickResponder(
            executor, bridge, store, work_root, {'isolate_tasks': True}, self.root / 'inputs',
            resources=Resources(2),
        )

        class BridgedNode:
            def __init__(self, portal, user):
                self.user = user
            def ensure(self):
                return 'bsource-' + self.user
            def status(self):
                return {'aid': 'bsource-' + self.user}
            def delegate(self, peer, text):
                return bridge.create_task(peer, 'bsource-' + self.user, text)
            def message(self, tid, text):
                bridge.add_requester_message(tid, text)
            def thread(self, tid):
                return bridge.thread_view(tid)

        queued = []
        service = Service(self.portal, BridgedNode, spawn=lambda fn, *args: queued.append((fn, args)))
        conv_id = service.create_conversation('u1', {'agent_id': 'a1'})['id']

        def run_turn(user_text):
            service.send('u1', conv_id, {'text': user_text, 'idempotency_key': str(uuid.uuid4())})
            fn, args = queued.pop(0)
            fn(*args)
            view_before = service.conversation('u1', conv_id, refresh=False)
            with service.db() as c:
                tid = c.execute('SELECT task_id FROM conversations WHERE id=?', (conv_id,)).fetchone()['task_id']
            # Provider picks up and answers
            summary = {'id': tid, 'peer': 'bsource-u1', 'state': 'submitted',
                       'latest': {'id': bridge.get(tid)['messages'][-1]['id'], 'role': 'requester'}}
            self.assertTrue(quick.offer(summary, None))
            deadline = time.monotonic() + 5
            while bridge.get(tid)['state'] != 'completed' and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertEqual(bridge.get(tid)['state'], 'completed')
            return service.conversation('u1', conv_id, refresh=True)

        # Turn 1: initial context establishes native session and emits sanitized steps
        turn1 = run_turn('帮我检查一下 engine.py 里的超时配置，详细说明原因' + '。' * 200)
        self.assertEqual(turn1['state'], 'completed')
        self.assertEqual(turn1['continuation_mode'], 'native_session')
        self.assertTrue(turn1['session_active'])
        self.assertIsNotNone(turn1['last_trace'])
        steps = turn1['last_trace']['steps']
        self.assertGreaterEqual(len(steps), 3)
        # Verify credential & local path sanitization!
        all_details = ' '.join(s.get('detail', '') for s in steps)
        self.assertNotIn('sk-1234567890abcdef', all_details)
        self.assertNotIn('/Users/alice/secret', all_details)
        self.assertIn('[redacted]', all_details)
        self.assertIn('repo/engine.py', all_details)
        # Verify receipt metadata stays pure
        self.assertEqual(turn1['messages'][-1]['metadata'], {'anet.receipt_verified': 'verified'})

        # Turn 2: follow-up should send delta-only payload and reuse the exact native session
        turn2 = run_turn('那帮我改成 15 秒吧')
        self.assertEqual(turn2['state'], 'completed')
        self.assertTrue(turn2['last_trace']['session_reused'])
        self.assertEqual(turn2['last_trace']['usage']['cached_input_tokens'] > 0, True)

        # Verify executor reused the exact session_id and workspace, and prompt shrank dramatically
        self.assertEqual(len(executor.calls), 2)
        self.assertFalse(executor.calls[0]['reused'])
        self.assertTrue(executor.calls[1]['reused'])
        self.assertEqual(executor.calls[0]['work_dir'], executor.calls[1]['work_dir'])
        self.assertLess(len(executor.calls[1]['prompt']), len(executor.calls[0]['prompt']) * 0.25)
        self.assertNotIn('BACKGROUND step', executor.calls[1]['prompt'])

    def test_queue_while_busy_auto_dispatches_and_supports_removal(self):
        queued_jobs = []
        service = Service(self.portal, fixtures.Node, spawn=lambda fn, *args: queued_jobs.append((fn, args)))
        conv = service.create_conversation('u1', {'agent_id': 'a1'})['id']

        # Send Turn 1
        service.send('u1', conv, {'text': 'first', 'idempotency_key': str(uuid.uuid4())})
        fn, args = queued_jobs.pop(0)
        fn(*args)
        task1 = fixtures.Node.sends[0][2]

        # Legacy caller without queue=True still gets 422 while busy
        with self.assertRaises(ChatError) as ctx:
            service.send('u1', conv, {'text': 'blocked', 'idempotency_key': str(uuid.uuid4())})
        self.assertEqual(ctx.exception.status, 422)

        # Queueing with queue=True succeeds while busy
        q1 = service.send('u1', conv, {'text': 'second queued', 'idempotency_key': str(uuid.uuid4()), 'queue': True})
        q2 = service.send('u1', conv, {'text': 'third queued', 'idempotency_key': str(uuid.uuid4()), 'queue': True})
        self.assertTrue(q1['queued'])
        self.assertEqual(q1['state'], 'queued')

        view = service.conversation('u1', conv)
        self.assertEqual([m['text'] for m in view['queued_messages']], ['second queued', 'third queued'])
        self.assertTrue(view['can_cancel'])

        # Remove third queued message before dispatch
        service.cancel_queued('u1', conv, q2['id'])
        view = service.conversation('u1', conv)
        self.assertEqual([m['text'] for m in view['queued_messages']], ['second queued'])

        # Complete Turn 1 -> Turn 2 should auto-promote into dispatch queue!
        fixtures.Node.threads[task1] = {'state': 'completed', 'messages': [{'msg_id': 'r1', 'from': 'bpeer1', 'body': 'done 1'}]}
        view_after = service.conversation('u1', conv)
        self.assertEqual(view_after['state'], 'sending')
        self.assertEqual(view_after['queued_messages'], [])
        self.assertEqual(len(queued_jobs), 1)
        fn, args = queued_jobs.pop(0)
        fn(*args)
        self.assertEqual(len(fixtures.Node.sends), 2)
        self.assertIn('second queued', fixtures.Node.sends[1][1])

    def test_unknown_state_refuses_queueing_and_cancel_requests_remote_stop(self):
        queued_jobs = []
        cancel_calls = []

        class CancelNode(fixtures.Node):
            def cancel(self, task_id):
                cancel_calls.append(task_id)
                return {'requested': True}

        service = Service(self.portal, CancelNode, spawn=lambda fn, *args: queued_jobs.append((fn, args)))
        conv = service.create_conversation('u1', {'agent_id': 'a1'})['id']
        service.send('u1', conv, {'text': 'long job', 'idempotency_key': str(uuid.uuid4())})
        fn, args = queued_jobs.pop(0)
        fn(*args)
        task1 = CancelNode.sends[0][2]

        # Cancel requests remote stop without forging terminal state locally
        res = service.cancel('u1', conv)
        self.assertTrue(res['cancel_requested'])
        self.assertEqual(cancel_calls, [task1])
        view = service.conversation('u1', conv)
        self.assertEqual(view['state'], 'working')
        self.assertTrue(any('取消请求' in m['text'] for m in view['messages']))

        # Once remote confirms canceled, canceling notice transitions cleanly
        CancelNode.threads[task1] = {'state': 'canceled', 'messages': []}
        view_canceled = service.conversation('u1', conv)
        self.assertEqual(view_canceled['state'], 'canceled')
        self.assertTrue(any('任务已按请求停止' in m['text'] and m['state'] == 'canceled' for m in view_canceled['messages']))
        self.assertFalse(any(m['state'] == 'canceling' for m in view_canceled['messages']))

        # Unknown state must refuse even queue=True
        with service.db() as c:
            c.execute("UPDATE conversations SET state='unknown' WHERE id=?", (conv,))
        with self.assertRaises(ChatError):
            service.send('u1', conv, {'text': 'should fail', 'idempotency_key': str(uuid.uuid4()), 'queue': True})

    def test_sse_live_stream_delivers_progress_and_completion_fast(self):
        """Start real HTTP server and verify SSE pushes live progress + final answer with low latency."""
        from http.server import BaseHTTPRequestHandler
        from socketserver import ThreadingMixIn
        from http.server import HTTPServer

        class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
            daemon_threads = True

        class MinimalPortal(fixtures.Portal):
            BASE = 'http://127.0.0.1'
            class Problem(Exception):
                def __init__(self, msg, status=400):
                    super().__init__(msg)
                    self.message, self.status = msg, status
            class Handler(BaseHTTPRequestHandler):
                def log_message(self, *args):
                    pass
                def rate(self, *args):
                    pass
                def do_GET(self):
                    self.dispatch('GET')
                def do_POST(self):
                    self.dispatch('POST')
                def do_DELETE(self):
                    self.dispatch('DELETE')
                def respond(self, payload, status=200):
                    raw = json.dumps(payload, ensure_ascii=False).encode('utf-8')
                    self.send_response(status)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)

        sse_root = self.root / 'sse_portal'
        sse_root.mkdir()
        portal = MinimalPortal(sse_root)
        service = Service(portal, fixtures.Node)
        tok = service.create_token('u1', {'name': 'sse-test', 'agent_ids': ['a1'], 'scopes': ['chat:read', 'chat:write'], 'expires_days': 7})['token']
        conv = service.create_conversation('u1', {'agent_id': 'a1'})['id']

        httpd = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(portal, service))
        port = httpd.server_address[1]
        server_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        server_thread.start()
        try:
            # Send message via HTTP API
            conn = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
            headers = {'Authorization': 'Bearer ' + tok, 'Content-Type': 'application/json'}
            conn.request('POST', f'/api/v1/conversations/{conv}/messages',
                         json.dumps({'text': 'hello sse', 'idempotency_key': str(uuid.uuid4())}), headers)
            resp = conn.getresponse()
            self.assertEqual(resp.status, 202)
            resp.read()
            conn.close()

            # Wait briefly for dispatch thread to submit task
            deadline = time.monotonic() + 3
            while not fixtures.Node.sends and time.monotonic() < deadline:
                time.sleep(0.02)
            task_id = fixtures.Node.sends[0][2]

            # Open real SSE connection
            sse_conn = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
            sse_conn.request('GET', f'/api/v1/conversations/{conv}/events', headers={'Authorization': 'Bearer ' + tok})
            sse_resp = sse_conn.getresponse()
            self.assertEqual(sse_resp.status, 200)
            self.assertIn('text/event-stream', sse_resp.getheader('Content-Type', ''))

            received = []
            def read_events():
                ev_name = None
                while True:
                    line = sse_resp.readline()
                    if not line:
                        break
                    text = line.decode('utf-8').strip()
                    if text.startswith('event: '):
                        ev_name = text[7:]
                    elif text.startswith('data: '):
                        data = json.loads(text[6:])
                        received.append((ev_name, time.monotonic(), data))
                        if data.get('state') == 'completed':
                            break

            reader = threading.Thread(target=read_events, daemon=True)
            reader.start()

            # Wait for initial snapshot
            deadline = time.monotonic() + 3
            while not received and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertEqual(received[0][0], 'snapshot')

            # Simulate remote progress then completion and measure push latency
            t_progress = time.monotonic()
            status_body = 'TASKD ' + json.dumps({
                'protocol': 'taskd/1', 'task': task_id, 'state': 'running',
                'activity': {'kind': 'command', 'label': '正在执行命令', 'detail': 'pytest -q'},
                'steps': [{'kind': 'command', 'label': '正在执行命令', 'detail': 'pytest -q', 'at': time.time()}],
                'preview': '正在跑单元测试…',
            }, ensure_ascii=False)
            fixtures.Node.threads[task_id] = {'state': 'working', 'messages': [{'msg_id': 'p1', 'from': 'bpeer1', 'body': status_body}]}
            service.refresh('u1', conv)

            deadline = time.monotonic() + 3
            while len(received) < 2 and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertGreaterEqual(len(received), 2)
            push_latency = received[1][1] - t_progress
            self.assertLess(push_latency, 0.5)
            self.assertEqual(received[1][2]['progress']['activity']['detail'], 'pytest -q')

            fixtures.Node.threads[task_id]['state'] = 'completed'
            fixtures.Node.threads[task_id]['messages'].append({'msg_id': 'f1', 'from': 'bpeer1', 'body': '全部通过！'})
            service.refresh('u1', conv)
            reader.join(timeout=3)
            self.assertEqual(received[-1][2]['state'], 'completed')
            self.assertEqual(received[-1][2]['messages'][-1]['text'], '全部通过！')
            sse_conn.close()
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_proc_streaming_and_codex_jsonl_parser(self):
        """Verify proc.run streams stdout lines in real time and Codex JSONL parser emits steps + usage."""
        captured = []
        usage_box = {}
        script = (
            'import json, sys, time\n'
            'events = [\n'
            '  {"type":"thread.started","thread_id":"t_1"},\n'
            '  {"type":"turn.started"},\n'
            '  {"type":"item.started","item":{"type":"command_execution","command":"pytest tests/"}},\n'
            '  {"type":"item.completed","item":{"type":"agent_message","text":"分析完成"}},\n'
            '  {"type":"turn.completed","usage":{"input_tokens":1500,"cached_input_tokens":1200,"output_tokens":120}}\n'
            ']\n'
            'for e in events:\n'
            '  print(json.dumps(e), flush=True)\n'
            '  time.sleep(0.03)\n'
        )
        act_root = self.root / 'act'
        act_root.mkdir()
        act = Activity(act_root)
        from taskd.activity import execution
        with execution(act, 't1', 30, on_step=lambda item: captured.append(item)):
            r = proc.run([sys.executable, '-c', script], timeout=10,
                         on_stdout_line=lambda line: _parse_codex_event(line, usage_box))
        self.assertTrue(r.ok)
        self.assertEqual(usage_box, {'input_tokens': 1500, 'cached_input_tokens': 1200, 'output_tokens': 120})
        kinds = [c['kind'] for c in captured]
        self.assertIn('session', kinds)
        self.assertIn('command', kinds)
        self.assertIn('streaming', kinds)

    def test_anet_transport_get_uses_persistent_mcp_fast_path(self):
        """Verify AnetTransport.get avoids spawning CLI subprocesses when persistent MCP get_task succeeds."""
        transport = AnetTransport(anet='/nonexistent/anet')
        cli_calls = []
        transport.cli = lambda *args, **kwargs: (cli_calls.append(args), {'id': 'ix_fallback', 'metadata': {}, 'status': {'state': 'completed'}, 'history': []})[1]

        class FakeMCP:
            tools = {'get_task'}
            def alive(self):
                return True
            def call(self, name, args, timeout=30):
                if args['task_id'] == 'ix_fast':
                    return {'id': 'ix_fast', 'metadata': {'anet.peer_aid': 'bpeer', 'anet.role': 'provider'},
                            'status': {'state': 'TASK_STATE_WORKING'}, 'history': []}
                return {'id': 'ix_fallback', 'truncated': True}

        transport._mcp = FakeMCP()
        fast = transport.get('ix_fast')
        self.assertEqual(fast['state'], 'working')
        self.assertEqual(cli_calls, [])

        # Truncated MCP response falls back cleanly to CLI
        fb = transport.get('ix_fallback')
        self.assertEqual(fb['id'], 'ix_fallback')
        self.assertEqual(len(cli_calls), 1)

    def test_node_bearer_token_can_drive_chat_and_cannot_manage_tokens(self):
        """Connected node_token authenticates /api/chat/* as owner, while /api/access-tokens refuses it."""
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from socketserver import ThreadingMixIn

        class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
            daemon_threads = True

        node_secret = 'valid-node-token-xyz'

        class NodeAuthPortal(fixtures.Portal):
            BASE = 'http://127.0.0.1'

            class Problem(Exception):
                def __init__(self, msg, status=400):
                    super().__init__(msg)
                    self.message, self.status = msg, status

            class Handler(BaseHTTPRequestHandler):
                def log_message(self, *args):
                    pass
                def rate(self, *args):
                    pass
                def do_GET(self):
                    self.dispatch('GET')
                def do_POST(self):
                    self.dispatch('POST')
                def do_DELETE(self):
                    self.dispatch('DELETE')
                def user(self, c, mutation=False):
                    raise NodeAuthPortal.Problem('请先登录', 401)
                def node(self, c):
                    if self.headers.get('Authorization', '') == 'Bearer ' + node_secret:
                        return {'id': 'd1', 'owner_id': 'u1', 'kind': 'device', 'name': 'WinPC'}
                    raise NodeAuthPortal.Problem('节点凭证无效或已撤销', 401)
                def respond(self, payload, status=200):
                    raw = json.dumps(payload, ensure_ascii=False).encode('utf-8')
                    self.send_response(status)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)

        node_root = self.root / 'node_chat_portal'
        node_root.mkdir()
        portal = NodeAuthPortal(node_root)
        service = Service(portal, fixtures.Node)
        httpd = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(portal, service))
        port = httpd.server_address[1]
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            def call(method, path, body=None, token=node_secret):
                conn = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
                headers = {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'}
                conn.request(method, path, json.dumps(body) if body is not None else None, headers)
                resp = conn.getresponse()
                data = json.loads(resp.read().decode('utf-8'))
                conn.close()
                return resp.status, data

            st, ags = call('GET', '/api/chat/agents')
            self.assertEqual(st, 200)
            self.assertTrue(any(a['id'] == 'a1' for a in ags['agents']))

            st, conv = call('POST', '/api/chat/conversations', {'agent_id': 'a1'})
            self.assertEqual(st, 201)
            cid = conv['id']

            st, sent = call('POST', f'/api/chat/conversations/{cid}/messages',
                            {'text': 'hello from windows', 'idempotency_key': str(uuid.uuid4())})
            self.assertEqual(st, 202)
            self.assertIn(sent['state'], ('sending', 'submitted', 'working', 'completed'))

            deadline = time.monotonic() + 3
            while not fixtures.Node.sends and time.monotonic() < deadline:
                time.sleep(0.02)
            st, view = call('GET', f'/api/chat/conversations/{cid}')
            self.assertEqual(st, 200)
            self.assertEqual(view['id'], cid)

            st_c, res_c = call('POST', f'/api/chat/conversations/{cid}/cancel', {})
            self.assertEqual(st_c, 202)
            self.assertTrue(res_c['cancel_requested'])

            # Bad node token -> 401
            st_bad, _ = call('GET', '/api/chat/agents', token='wrong-token')
            self.assertEqual(st_bad, 401)

            # /api/access-tokens must reject node_token -> 401
            st_tok, _ = call('GET', '/api/access-tokens')
            self.assertEqual(st_tok, 401)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_immediate_dispatch_progress_auth_guard_and_safe_attachments(self):
        """Verify immediate 0s dispatch steps, auth_ready=False 422 guard, and XSS-safe /files serving."""
        import base64
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from socketserver import ThreadingMixIn

        class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
            daemon_threads = True

        class ProfilePortal(fixtures.Portal):
            BASE = 'http://127.0.0.1'

            def agent_view(self, row, owner, user):
                base = super().agent_view(row, owner, user)
                if row['id'] == 'a1':
                    base['capabilities'] = {
                        'profiles': [
                            {'id': 'codex', 'label': 'Codex', 'harness': 'codex', 'installed': True,
                             'auth_ready': True, 'models': {'available': [{'id': 'gpt-5.4'}], 'efforts': ['auto', 'low', 'medium', 'high']}},
                            {'id': 'claude_code', 'label': 'Claude Code', 'harness': 'claude_code', 'installed': True,
                             'auth_ready': False, 'auth_hint': '请先在对端运行 claude login',
                             'models': {'available': [{'id': 'sonnet'}], 'efforts': ['auto', 'low']}},
                        ]
                    }
                return base

            class Problem(Exception):
                def __init__(self, msg, status=400):
                    super().__init__(msg)
                    self.message, self.status = msg, status

            class Handler(BaseHTTPRequestHandler):
                def log_message(self, *args):
                    pass
                def rate(self, *args):
                    pass
                def do_GET(self):
                    self.dispatch('GET')
                def do_POST(self):
                    self.dispatch('POST')
                def do_DELETE(self):
                    self.dispatch('DELETE')
                def user(self, c, mutation=False):
                    return {'id': 'u1', 'username': 'alice'}
                def node(self, c):
                    raise ProfilePortal.Problem('no node', 401)
                def respond(self, payload, status=200):
                    raw = json.dumps(payload, ensure_ascii=False).encode('utf-8')
                    self.send_response(status)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)

        p_root = self.root / 'profile_attach_portal'
        p_root.mkdir()
        portal = ProfilePortal(p_root)

        queued_jobs = []
        service = Service(portal, fixtures.Node, spawn=lambda fn, *args: queued_jobs.append((fn, args)))
        cid = service.create_conversation('u1', {'agent_id': 'a1'})['id']

        # 1. Selecting unauthenticated profile must return 422 with clear hint
        with self.assertRaises(ChatError) as ctx:
            service.send('u1', cid, {
                'text': 'test unauth',
                'profile': 'claude_code',
                'idempotency_key': str(uuid.uuid4()),
            })
        self.assertEqual(ctx.exception.status, 422)
        self.assertIn('claude login', ctx.exception.message)

        # 2. Sending with PNG + text file records immediate 0s dispatch progress BEFORE background worker runs
        png_1x1 = base64.b64decode(
            'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='
        )
        sent = service.send('u1', cid, {
            'text': '请查看截图与说明',
            'profile': 'codex',
            'reasoning_effort': 'auto',
            'attachments': [
                {'name': 'screen.png', 'media_type': 'image/png', 'content_base64': base64.b64encode(png_1x1).decode('ascii')},
                {'name': 'note.html', 'media_type': 'text/html', 'content_base64': base64.b64encode(b'<script>alert(1)</script>').decode('ascii')},
            ],
            'idempotency_key': str(uuid.uuid4()),
        })
        self.assertEqual(sent['state'], 'sending')
        snap0 = service.conversation('u1', cid)
        self.assertIsNotNone(snap0['progress'])
        self.assertGreaterEqual(len(snap0['progress']['steps']), 1)
        self.assertEqual(len(snap0['messages'][-1]['attachments']), 2)
        mid = snap0['messages'][-1]['id']

        # Execute background dispatch and verify HTTP /files/<mid>/<idx> headers
        fn, args = queued_jobs.pop(0)
        fn(*args)

        httpd = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(portal, service))
        port = httpd.server_address[1]
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            conn = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
            conn.request('GET', f'/api/chat/conversations/{cid}/files/{mid}/0')
            r0 = conn.getresponse()
            body0 = r0.read()
            self.assertEqual(r0.status, 200)
            self.assertEqual(body0, png_1x1)
            self.assertEqual(r0.getheader('Content-Type'), 'image/png')
            self.assertEqual(r0.getheader('X-Content-Type-Options'), 'nosniff')
            self.assertIn('inline', r0.getheader('Content-Disposition', ''))

            conn.request('GET', f'/api/chat/conversations/{cid}/files/{mid}/1')
            r1 = conn.getresponse()
            r1.read()
            self.assertEqual(r1.status, 200)
            self.assertEqual(r1.getheader('X-Content-Type-Options'), 'nosniff')
            # HTML must NEVER be served inline or as text/html!
            self.assertIn('attachment', r1.getheader('Content-Disposition', ''))
            self.assertNotIn('text/html', r1.getheader('Content-Type', ''))
            conn.close()
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_multi_workspace_privacy_validation_and_session_boundary(self):
        import server as portal_server

        raw_caps = {
            'protocol': 'taskd/1',
            'workspaces': [
                {'id': 'ws-main', 'name': 'agent-space', 'is_default': True, 'path_hint': 'D:\\Projects\\agent-space'},
                {'id': 'ws-eps', 'name': 'EPSMCP', 'is_default': False, 'auto_discovered': True, 'path_hint': 'D:\\Projects\\EPSMCP'},
            ],
        }
        owner_caps = portal_server.long_task_caps(raw_caps, is_owner=True)
        visitor_caps = portal_server.long_task_caps(raw_caps, is_owner=False)
        self.assertEqual(owner_caps['workspaces'][0].get('path_hint'), 'D:\\Projects\\agent-space')
        self.assertNotIn('path_hint', visitor_caps['workspaces'][0])

        class WsPortal(fixtures.Portal):
            def agent_view(self, *args, **kwargs):
                v = super().agent_view(*args, **kwargs)
                if v['id'] == 'a1':
                    v['capabilities'] = owner_caps
                return v

        ws_root = self.root / 'ws_portal'
        ws_root.mkdir()
        portal = WsPortal(ws_root)
        queued_jobs = []
        service = Service(portal, fixtures.Node, spawn=lambda fn, *args: queued_jobs.append((fn, args)))

        agents = service.agents('u1')['agents']
        a1 = next(a for a in agents if a['id'] == 'a1')
        self.assertEqual([w['id'] for w in a1['workspaces']], ['ws-main', 'ws-eps'])

        cid = service.create_conversation('u1', {'agent_id': 'a1'})['id']
        # Unknown workspace id must fail with 422
        with self.assertRaises(ChatError) as ctx:
            service.send('u1', cid, {'text': 'hi', 'workspace': 'nonexistent', 'idempotency_key': str(uuid.uuid4())})
        self.assertEqual(ctx.exception.status, 422)

        # Turn 1 in ws-main
        fixtures.Node.sends.clear()
        service.send('u1', cid, {'text': 'turn1 in main', 'workspace': 'ws-main', 'idempotency_key': str(uuid.uuid4())})
        fn, args = queued_jobs.pop(0)
        fn(*args)
        t1_aid, raw_msg1, t1 = fixtures.Node.sends[-1]
        body1 = json.loads(raw_msg1.split('\n', 1)[1])
        self.assertEqual(body1['workspace'], 'ws-main')
        trace_hdr = json.dumps({
            'protocol': 'taskd/1', 'task': t1, 'state': 'running',
            'session_ref': 'sess_0123456789abcdef01234567', 'session_reused': True,
            'workspace': 'ws-main', 'workspace_name': 'agent-space',
            'elapsed_s': 1.2, 'steps': [],
        })
        fixtures.Node.threads[t1] = {
            'state': 'completed',
            'messages': [{'msg_id': 'r-ws1', 'from': t1_aid, 'body': 'done 1\n\nTASKD ' + trace_hdr}],
        }
        snap1 = service.conversation('u1', cid)
        self.assertEqual(snap1['continuation_mode'], 'native_session')
        self.assertEqual(snap1['last_trace'].get('workspace_name'), 'agent-space')

        # Turn 2 switches workspace to ws-eps -> must send history instead of delta-only native session continuation!
        service.send('u1', cid, {'text': 'turn2 in eps', 'workspace': 'ws-eps', 'idempotency_key': str(uuid.uuid4())})
        fn, args = queued_jobs.pop(0)
        fn(*args)
        body2 = json.loads(fixtures.Node.sends[-1][1].split('\n', 1)[1])
        self.assertEqual(body2['workspace'], 'ws-eps')
        self.assertNotIn('session_ref', body2)
        self.assertGreaterEqual(len(body2.get('history', [])), 2)


if __name__ == '__main__':
    unittest.main()
