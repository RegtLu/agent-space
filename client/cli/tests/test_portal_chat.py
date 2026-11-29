import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from anet_account import portal_chat
from anet_setup import __main__ as cli
from anet_setup.backend import execute


class _FakeResponse:
    def __init__(self, payload):
        self._data = json.dumps(payload, ensure_ascii=False).encode('utf-8')

    def read(self, n=-1):
        return self._data[:n] if n and n > 0 else self._data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class PortalChatTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        (self.root / 'portal').mkdir(mode=0o700)
        self.ctx = {'schema': 'anet-desktop-runtime/1', 'anet_root': str(self.root), 'node_root': str(self.root / 'taskd')}

    def _write_creds(self, username='admin', token='node-secret-abc'):
        folder = self.root / 'portal'
        (folder / 'account.json').write_text(json.dumps({'portal': 'https://124.222.173.36:8888', 'username': username}), encoding='utf-8')
        (folder / 'account.json').chmod(0o600)
        (folder / 'connection.json').write_text(json.dumps({'portal': 'https://124.222.173.36:8888', 'node_token': token}), encoding='utf-8')
        (folder / 'connection.json').chmod(0o600)

    def test_requires_login_without_crashing(self):
        res = execute({'action': 'portal.graph'}, self.ctx)
        self.assertEqual(res['state'], 'not_logged_in')
        self.assertTrue(res['ok'])

    def test_graph_open_send_cancel_roundtrip(self):
        self._write_creds()
        calls = []
        aid = 'a' * 24
        cid = 'b' * 32
        mid = 'c' * 32

        class FakeOpener:
            def open(self, req, timeout=30):
                calls.append((req.get_method(), req.full_url, req.headers.get('Authorization'), req.data))
                url = req.full_url
                if url.endswith('/api/node/graph'):
                    return _FakeResponse({'members': [{'key': 'm1', 'name': 'Admin', 'is_me': True, 'nodes': [{'id': aid, 'kind': 'agent', 'name': 'eps', 'status': 'ready', 'receive_ready': True}]}], 'links': []})
                if url.endswith('/api/chat/conversations') and req.get_method() == 'GET':
                    return _FakeResponse({'conversations': []})
                if url.endswith('/api/chat/conversations') and req.get_method() == 'POST':
                    return _FakeResponse({'id': cid, 'agent_id': aid, 'state': 'idle'})
                if url.endswith('/messages'):
                    return _FakeResponse({'id': mid, 'state': 'sending', 'queued': False})
                if url.endswith('/cancel'):
                    return _FakeResponse({'ok': True, 'cancel_requested': True})
                if url.endswith('/queue/' + mid):
                    return _FakeResponse({'ok': True})
                if url.endswith('/' + cid):
                    return _FakeResponse({'id': cid, 'agent_id': aid, 'state': 'completed', 'messages': [{'role': 'user', 'text': 'hi'}], 'queued_messages': []})
                raise AssertionError('unexpected url: ' + url)

        with patch.object(portal_chat, 'build_opener', return_value=FakeOpener()):
            g = execute({'action': 'portal.graph'}, self.ctx)
            self.assertEqual(g['state'], 'ready')
            self.assertEqual(len(g['graph']['members']), 1)
            self.assertNotIn('node-secret-abc', json.dumps(g))

            opened = execute({'action': 'portal.open_agent_chat', 'agent_id': aid}, self.ctx)
            self.assertEqual(opened['thread']['id'], cid)

            sent = execute({'action': 'portal.send', 'conversation_id': cid, 'text': 'hi', 'idempotency_key': 'k1', 'queue': True}, self.ctx)
            self.assertEqual(sent['state'], 'ready')
            self.assertEqual(json.loads(calls[-2][3].decode('utf-8'))['queue'], True)

            canceled = execute({'action': 'portal.cancel', 'conversation_id': cid}, self.ctx)
            self.assertTrue(canceled['result']['cancel_requested'])

            dq = execute({'action': 'portal.cancel_queued', 'conversation_id': cid, 'message_id': mid}, self.ctx)
            self.assertTrue(dq['ok'])

        for _, _, auth, _ in calls:
            self.assertEqual(auth, 'Bearer node-secret-abc')

    def test_refuses_bad_ids_and_paths(self):
        self._write_creds()
        bad = execute({'action': 'portal.open_agent_chat', 'agent_id': '../bad'}, self.ctx)
        self.assertEqual(bad['state'], 'error')
        with self.assertRaises(portal_chat.NetworkError):
            portal_chat._call_portal('https://124.222.173.36:8888', 'tok', 'GET', '/api/access-tokens')

    def test_rpc_loop_handles_multiple_requests(self):
        rt = self.root / 'runtime.json'
        rt.write_text(json.dumps(self.ctx), encoding='utf-8')
        stdin = io.StringIO(json.dumps({'action': 'portal.graph'}) + '\n' + json.dumps({'action': 'bad.op'}) + '\n')
        stdout = io.StringIO()
        with patch.object(sys, 'stdin', stdin), patch.object(sys, 'stdout', stdout):
            rc = cli.main(['rpc', '--loop', '--runtime', str(rt)])
        self.assertEqual(rc, 0)
        lines = [json.loads(l) for l in stdout.getvalue().strip().splitlines()]
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0]['state'], 'not_logged_in')
        self.assertEqual(lines[1]['state'], 'error')

    def test_rpc_loop_decodes_utf8_and_gbk_chinese_binary_streams(self):
        rt = self.root / 'runtime.json'
        rt.write_text(json.dumps(self.ctx), encoding='utf-8')
        utf8_line = (json.dumps({'action': 'portal.send', 'text': '现在有啥未完成的'}, ensure_ascii=False) + '\n').encode('utf-8')
        gbk_line = (json.dumps({'action': 'portal.send', 'text': '现在有啥未完成的'}, ensure_ascii=False) + '\n').encode('gb18030')
        raw_in = io.BytesIO(utf8_line + gbk_line)
        raw_out = io.BytesIO()
        fake_in = io.TextIOWrapper(raw_in, encoding='utf-8')
        fake_out = io.TextIOWrapper(raw_out, encoding='utf-8')
        with patch.object(sys, 'stdin', fake_in), patch.object(sys, 'stdout', fake_out):
            rc = cli.main(['rpc', '--loop', '--runtime', str(rt)])
        self.assertEqual(rc, 0)
        lines = [json.loads(l) for l in raw_out.getvalue().decode('utf-8').strip().splitlines()]
        self.assertEqual(len(lines), 2)
        for item in lines:
            self.assertEqual(item['state'], 'not_logged_in')
            self.assertNotIn('codec', item.get('message', ''))

    def test_open_agent_chat_skips_stale_canceled_thread(self):
        self._write_creds()
        aid = '0747232d898eeb2d6013ee85'
        dead_cid = 'bcafbe93a4f140e3a32eff8a134ab307'
        good_cid = 'bbce380dcc6f4058929f938e9572d704'

        class FakeOpener:
            def open(self, req, timeout=30):
                url = req.full_url
                if url.endswith('/api/chat/conversations') and req.get_method() == 'GET':
                    return _FakeResponse({'conversations': [
                        {'id': dead_cid, 'agent_id': aid, 'state': 'canceled'},
                        {'id': good_cid, 'agent_id': aid, 'state': 'completed'},
                    ]})
                if url.endswith('/' + good_cid):
                    return _FakeResponse({'id': good_cid, 'agent_id': aid, 'state': 'completed', 'messages': []})
                raise AssertionError('unexpected url: ' + url)

        with patch.object(portal_chat, 'build_opener', return_value=FakeOpener()):
            opened = execute({'action': 'portal.open_agent_chat', 'agent_id': aid}, self.ctx)
            self.assertEqual(opened['thread']['id'], good_cid)


if __name__ == '__main__':
    unittest.main()
