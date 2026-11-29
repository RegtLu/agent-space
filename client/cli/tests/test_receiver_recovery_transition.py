import contextlib
import hashlib
import json
import sys
import tempfile
from pathlib import Path
import unittest
import time
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from anet_account import service
from anet_harnesses.receiver_config import Receiver, digest
from anet_harnesses.workbuddy_mcp import Conflict


class RecoveryReceiverTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        (self.root/'portal').mkdir()
        (self.root/'home').mkdir()
        self.receiver = Receiver({'anet_root': str(self.root), 'config_home': str(self.root/'home')})
        self.script = self.root/'portal/connector.py'
        self.script.write_bytes(b'reviewed recovery connector fixture')
        self.sha = hashlib.sha256(self.script.read_bytes()).hexdigest()
        self.marker = self.root/'portal/client-companion.json'
        self.marker.write_text(json.dumps({'schema':'anet-client-companion/1','source':'bundled'}))
        self.pin = patch.object(service, 'PREVIOUS_COMPANION_SHA256', {self.sha})
        self.pin.start(); self.addCleanup(self.pin.stop)
        self.lock = patch.object(self.receiver.client, 'locked', side_effect=contextlib.nullcontext)
        self.lock.start(); self.addCleanup(self.lock.stop)

    def test_recovered_agent_can_use_reviewed_companion(self):
        old, new = self.receiver.companion_snapshot({'kind':'agent'})
        self.assertEqual(old, self.sha)
        self.assertNotEqual(old, new)

    def test_unknown_code_and_operator_owned_marker_are_preserved(self):
        self.script.write_bytes(b'operator modification')
        with self.assertRaisesRegex(Conflict, 'receiver_companion_upgrade_required'):
            self.receiver.companion_snapshot({'kind':'agent'})
        self.script.write_bytes(b'reviewed recovery connector fixture')
        self.marker.write_text(json.dumps({'schema':'anet-client-companion/1','source':'existing'}))
        with self.assertRaisesRegex(Conflict, 'receiver_companion_upgrade_required'):
            self.receiver.companion_snapshot({'kind':'agent'})

    def test_clear_and_restore_connection_mode(self):
        mode = self.root/'portal/connection-only'
        mode.write_bytes(b'1\n')
        plan = {'connection_only':True, 'before_connection_only':digest(b'1\n')}
        before = self.receiver.clear_connection_only(plan)
        self.assertFalse(mode.exists())
        with patch('anet_harnesses.receiver_config.private_raw', side_effect=lambda p,b:p.write_bytes(b)):
            self.receiver.restore_connection_only(before)
        self.assertEqual(mode.read_bytes(), b'1\n')

    def test_operator_mode_change_is_not_overwritten(self):
        mode = self.root/'portal/connection-only'
        mode.write_bytes(b'changed')
        with self.assertRaisesRegex(Conflict, 'receiver_plan_changed'):
            self.receiver.clear_connection_only({'connection_only':True,'before_connection_only':digest(b'1\n')})
        self.assertEqual(mode.read_bytes(), b'changed')

        self.receiver.restore_connection_only(b'1\n')
        self.assertEqual(mode.read_bytes(), b'changed')

    def idle_with_heartbeat(self, heartbeat, config=None, *, daemon_stopped=False, tasks=None):
        self.receiver.task.mkdir(exist_ok=True)
        (self.receiver.task/'status.json').write_text(json.dumps({'ts':time.time(), **heartbeat}))
        self.receiver.config_path.write_text(json.dumps(config or {}))
        def native(args):
            return SimpleNamespace(returncode=0, stdout=json.dumps(
                {'maintenance':{'active':False}} if args[0]=='status' else {'tasks':tasks or []}))
        with patch.object(self.receiver.client, 'run_native', side_effect=native):
            return self.receiver.idle(daemon_stopped=daemon_stopped)

    def test_requester_only_without_work_counts_is_idle(self):
        self.idle_with_heartbeat({'executor':None,'accept_tasks':False,
                                 'inline_receipts':{'pending':0}})

    def test_missing_counts_with_possible_executor_is_unknown(self):
        for beat, config in [({'accept_tasks':False}, {}),
                             ({'executor':'codex','accept_tasks':True}, {}),
                             ({'executor':None,'accept_tasks':False}, {'executor':{'type':'codex'}}),
                             ({'executor':None,'accept_tasks':False,'work':{}}, {})]:
            with self.subTest(beat=beat, config=config):
                with self.assertRaisesRegex(Conflict, 'receiver_state_unknown'):
                    self.idle_with_heartbeat(beat, config)

    def test_requester_pending_receipt_and_receiver_work_still_block(self):
        for beat in [{'executor':None,'accept_tasks':False,'inline_receipts':{'pending':1}},
                     {'executor':'codex','accept_tasks':True,'work':{'counts':{'running':1}}}]:
            with self.subTest(beat=beat):
                with self.assertRaisesRegex(Conflict, 'receiver_busy'):
                    self.idle_with_heartbeat(beat)

    def test_locked_stopped_daemon_ignores_old_heartbeat_but_checks_native_tasks(self):
        beat = {'executor':None,'accept_tasks':False}
        config = {'executor':{'type':'codex'}}
        self.idle_with_heartbeat(beat, config, daemon_stopped=True)
        with self.assertRaisesRegex(Conflict, 'receiver_busy'):
            self.idle_with_heartbeat(beat, config, daemon_stopped=True, tasks=[{'id':'active'}])


if __name__ == '__main__':
    unittest.main()
