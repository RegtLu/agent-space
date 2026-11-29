import hashlib
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from anet_account import service
from anet_account.network import NetworkError, private_existing
from anet_harnesses import client_config

SOURCE = Path(service.__file__).with_name('companion') / 'connector.py'
spec = importlib.util.spec_from_file_location('acl_connector_test', SOURCE)
connector = importlib.util.module_from_spec(spec)
spec.loader.exec_module(connector)


class ConnectionRecoveryTests(unittest.TestCase):
    def test_service_error_preserves_actionable_code_without_raw_stderr(self):
        with patch.object(client_config, 'Client') as client:
            client.return_value.service.side_effect = NetworkError('companion_install_unverified')
            result = client_config.execute({'action': 'service', 'operation': 'start'}, {})
        self.assertFalse(result['ok'])
        self.assertEqual(result['code'], 'companion_install_unverified')
        self.assertIn('后台连接服务', result['detail'])

    def test_known_bundled_connector_is_upgraded_but_custom_code_is_preserved(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            stable = root / 'portal/connector.py'
            stable.parent.mkdir()
            stable.write_bytes(b'previous bundled connector fixture')
            previous = hashlib.sha256(stable.read_bytes()).hexdigest()
            for known in (True, False):
                marker = {'schema': 'anet-client-companion/1', 'source': 'bundled'}
                def read(path):
                    return {'kind': 'device'} if path.name == 'connection.json' else marker
                with (patch.object(service, 'read_private', side_effect=read),
                      patch.object(service, 'private_existing'), patch.object(service, 'write_private'),
                      patch.object(service, 'PREVIOUS_COMPANION_SHA256', {previous} if known else set()),
                      patch.object(service, 'inspect', side_effect=[{'running': False}, {'running': True}]),
                      patch.object(service.subprocess, 'run', return_value=types.SimpleNamespace(returncode=0)) as run):
                    service.ensure({'anet_root': str(root)}, types.SimpleNamespace(binary='anet.exe'), start_existing=True)
                self.assertEqual(run.call_args.args[0][1], str(SOURCE if known else stable))

    @unittest.skipUnless(os.name == 'nt', 'Windows ACL integration')
    def test_dotnet_acl_file_and_directory_with_polluted_module_environment(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder) / 'private'
            directory.mkdir()
            file = directory / 'probe.txt'
            file.write_text('probe')
            # An owner has WRITE_DAC implicitly but may lack WRITE_OWNER.
            # Restrict the fixture to Modify before recovering its private ACL.
            script = """
$ErrorActionPreference='Stop'
$sid=[System.Security.Principal.WindowsIdentity]::GetCurrent().User
$acl=New-Object System.Security.AccessControl.DirectorySecurity
$acl.SetAccessRuleProtection($true,$false)
$acl.AddAccessRule((New-Object System.Security.AccessControl.FileSystemAccessRule($sid,'Modify','ContainerInherit,ObjectInherit','None','Allow')))
[System.IO.Directory]::SetAccessControl($env:ANET_TEST_ACL_PATH,$acl)
"""
            env = {k: v for k, v in os.environ.items() if k.casefold() != 'psmodulepath'}
            env['ANET_TEST_ACL_PATH'] = str(directory)
            host = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
            subprocess.run([str(host), '-NoProfile', '-NonInteractive', '-Command', script],
                           env=env, capture_output=True, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
            with patch.dict(os.environ, {'PSMODULEPATH': r'Z:\missing-powershell7-modules'}):
                for path, is_directory in ((directory, True), (file, False)):
                    connector.protect_private(path)
                    private_existing(path, directory=is_directory)


if __name__ == '__main__':
    unittest.main()
