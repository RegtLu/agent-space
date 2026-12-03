"""Tests for taskd filesystem directory explorer and local Codex session resume."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

CLI_DIR = Path(__file__).resolve().parents[1]
TASKD_DIR = CLI_DIR / 'taskd_app'
for p in (str(CLI_DIR), str(TASKD_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from taskd.executors.base import ExecResult, Executor
from taskd.fs_explorer import browse_fs, list_dir_sessions, resolve_codex_resume_session
from taskd.quick import QuickResponder
from taskd.store import Store


class DummyTransport:
    def get(self, tid):
        return {'id': tid, 'messages': []}

    def reply(self, tid, text, state, files=None):
        return {'ok': True}


class DummyCodexExec(Executor):
    name = 'codex'
    caps = {'resume': True, 'assign_session': False, 'schema': True, 'images': True}

    def __init__(self, codex_home: str | None = None):
        self.codex_home = codex_home

    def run(self, prompt, *, work_dir, timeout, schema=None, session=None, mode='task', images=(), cancel=None, **kw):
        return ExecResult(True, text='ok', session_id=session or 'new_sid', duration=0.1)


class FsExplorerAndResumeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.proj_a = self.root / 'Projects' / 'EPSMCP'
        self.proj_b = self.root / 'Projects' / 'Notes'
        (self.proj_a / '.git').mkdir(parents=True)
        (self.proj_a / 'node_modules' / 'pkg').mkdir(parents=True)
        (self.proj_a / 'releases').mkdir(parents=True)
        self.proj_b.mkdir(parents=True)

        self.codex_home = self.root / 'mock_codex_home'
        sess_dir = self.codex_home / 'sessions' / '2026' / '11' / '30'
        sess_dir.mkdir(parents=True)

        self.sid1 = '019a91dc-20f6-7d91-9434-fa9fb1780e79'
        self.sid2 = '019a91dc-9999-7d91-9434-111122223333'

        (self.codex_home / 'session_index.jsonl').write_text(
            json.dumps({'id': self.sid1, 'thread_name': '修复 EPS 轨迹导入精度问题', 'updated_at': '2026-11-30T12:00:00Z'}, ensure_ascii=False) + '\n',
            encoding='utf-8',
        )
        (sess_dir / f'rollout-2026-11-30-{self.sid1}.jsonl').write_text(
            json.dumps({'type': 'session_meta', 'payload': {'id': self.sid1, 'cwd': str(self.proj_a), 'timestamp': '2026-11-30T11:50:00Z'}}) + '\n',
            encoding='utf-8',
        )
        (sess_dir / f'rollout-2026-11-30-{self.sid2}.jsonl').write_text(
            json.dumps({'type': 'session_meta', 'payload': {'id': self.sid2, 'cwd': str(self.proj_b), 'timestamp': '2026-11-30T10:00:00Z'}}) + '\n'
            + json.dumps({'type': 'response_item', 'payload': {'role': 'user', 'content': [{'type': 'input_text', 'text': '整理本周技术调研纪要'}]}}) + '\n',
            encoding='utf-8',
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_browse_fs_and_session_discovery(self):
        res_projects = browse_fs(
            str(self.root / 'Projects'),
            default_work_dir=self.proj_a,
            codex_homes=[self.codex_home],
        )
        self.assertTrue(res_projects['live_fs'])
        by_name = {e['name']: e for e in res_projects['entries']}
        self.assertIn('EPSMCP', by_name)
        self.assertTrue(by_name['EPSMCP']['is_project'])
        self.assertIn('Notes', by_name)
        self.assertFalse(by_name['Notes']['is_project'])

        res_eps = browse_fs(
            str(self.proj_a),
            default_work_dir=self.proj_a,
            codex_homes=[self.codex_home],
        )
        # Skips .git and node_modules, keeps releases
        self.assertEqual([e['name'] for e in res_eps['entries']], ['releases'])
        self.assertEqual(len(res_eps['sessions']), 1)
        self.assertEqual(res_eps['sessions'][0]['id'], self.sid1)
        self.assertEqual(res_eps['sessions'][0]['title'], '修复 EPS 轨迹导入精度问题')

        # Fallback title extraction when not in session_index.jsonl
        notes_sessions = list_dir_sessions(self.proj_b, codex_homes=[self.codex_home])
        self.assertEqual(len(notes_sessions), 1)
        self.assertEqual(notes_sessions[0]['title'], '整理本周技术调研纪要')

    def test_resolve_and_stage_codex_resume_in_quick_responder(self):
        isolated_home = self.root / 'taskd_isolated_codex'
        isolated_home.mkdir()
        self.assertIsNone(resolve_codex_resume_session('not-a-real-session', codex_homes=[self.codex_home]))

        staged = resolve_codex_resume_session(
            self.sid1,
            codex_homes=[self.codex_home],
            target_codex_home=isolated_home,
        )
        self.assertIsNotNone(staged)
        self.assertEqual(staged['id'], self.sid1)
        self.assertTrue(any(isolated_home.rglob(f'*{self.sid1}*.jsonl')))

        store = Store(self.root / 'taskd' / 'state')
        exec_obj = DummyCodexExec(codex_home=str(isolated_home))
        qr = QuickResponder(exec_obj, DummyTransport(), store, self.proj_b, {}, self.root / 'inputs')
        payload_msg = '来自用户的直接对话。\n' + json.dumps({
            'conversation_id': 'conv_test_1',
            'message': '接着刚才的进度跑完测试',
            'work_dir_path': str(self.proj_a),
            'resume_session_id': self.sid1,
        }, ensure_ascii=False)
        prompt, sample, sinfo = qr._prompt(
            [{'id': 'm1', 'role': 'requester', 'text': payload_msg}],
            'ix_test_123456',
            peer='bpeer_owner',
        )
        self.assertEqual(prompt, '接着刚才的进度跑完测试')
        self.assertEqual(sinfo['work_dir'], str(self.proj_a))
        self.assertEqual(sinfo['workspace_name'], 'EPSMCP')
        self.assertEqual(sinfo['session_id'], self.sid1)
        self.assertTrue(sinfo['session_reused'])


if __name__ == '__main__':
    unittest.main()
