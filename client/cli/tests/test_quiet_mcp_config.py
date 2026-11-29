import json
import sys
import tempfile
import types
import unittest
from pathlib import Path

if sys.version_info < (3, 11):
    try:
        import tomli as _toml  # type: ignore
    except ImportError:
        _toml = types.ModuleType('tomllib')
        def _loads(s):
            # Minimal fixture parser for [mcp_servers.anet] in Python <3.11 test hosts
            out = {}
            sec = None
            for line in s.splitlines():
                line = line.strip()
                if not line or line.startswith('#'):
                    continue
                if line == '[mcp_servers.anet]':
                    sec = out.setdefault('mcp_servers', {}).setdefault('anet', {})
                elif sec is not None and '=' in line:
                    k, v = [x.strip() for x in line.split('=', 1)]
                    if v.startswith('{') and v.endswith('}'):
                        inner = v[1:-1].strip()
                        ek, ev = [x.strip() for x in inner.split('=', 1)]
                        sec[k] = {json.loads(ek): json.loads(ev)}
                    else:
                        sec[k] = json.loads(v)
            return out
        _toml.loads = _loads
        sys.modules.setdefault('tomllib', _toml)

from anet_harnesses.client_config import Client, Conflict


class QuietMcpConfigTest(unittest.TestCase):
    def test_quiet_mcp_wrapper_recognized_as_configured(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            node = root / '.anet'
            home = root / 'home'
            quiet = node / 'client/quiet-mcp/anet-mcp-quiet.exe'
            anet_bin = node / 'maintenance/versions/v1/anet.exe'
            quiet.parent.mkdir(parents=True)
            anet_bin.parent.mkdir(parents=True)
            quiet.write_bytes(b'MZ')
            anet_bin.write_bytes(b'MZ')

            codex_cfg = home / '.codex/config.toml'
            codex_cfg.parent.mkdir(parents=True)
            codex_cfg.write_text(
                '# >>> anet (managed by `anet agents wire`; edits inside this block are overwritten) >>>\n'
                '[mcp_servers.anet]\n'
                f'command = {json.dumps(str(quiet))}\n'
                f'args = {json.dumps([str(anet_bin), "mcp"])}\n'
                f'env = {{ "ANET_DATA_DIR" = {json.dumps(str(node))} }}\n'
                '# <<< anet <<<\n',
                encoding='utf-8',
            )

            client = Client({'anet_root': str(node), 'config_home': str(home), 'anet_binary': str(anet_bin)})
            info = client.agent('codex')
            self.assertEqual(info['state'], 'configured')
            self.assertTrue(info['configured'])
            self.assertNotIn('同名工具', info['detail'])

    def test_foreign_server_still_raises_conflict(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            node = root / '.anet'
            home = root / 'home'
            node.mkdir(parents=True)
            home.mkdir(parents=True)
            client = Client({'anet_root': str(node), 'config_home': str(home)})
            with self.assertRaises(Conflict) as ctx:
                client.owned({'command': str(root / 'other-mcp.exe'), 'args': ['serve'], 'env': {'ANET_DATA_DIR': str(node)}})
            self.assertEqual(str(ctx.exception), 'existing_anet_entry_belongs_to_another_server')


if __name__ == '__main__':
    unittest.main()
