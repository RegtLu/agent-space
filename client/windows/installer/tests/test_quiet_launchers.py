import importlib.util
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('quiet_launcher_build', ROOT / 'build.py')
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


@unittest.skipUnless(os.name == 'nt', 'Windows native launcher integration')
class QuietLauncherTests(unittest.TestCase):
    def test_gui_launchers_preserve_stdio_and_hide_real_console_child(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            builder.build_quiet_launchers(root)
            for name in ('anet-local-quiet.exe', 'anet-mcp-quiet.exe'):
                target = root / 'frontend/harnesses/bin' / name
                data = target.read_bytes()
                pe = struct.unpack_from('<I', data, 60)[0]
                self.assertEqual(struct.unpack_from('<H', data, pe + 24 + 68)[0], 2)
                child = "import ctypes,sys; assert ctypes.windll.kernel32.GetConsoleWindow()==0; sys.stdout.buffer.write(sys.stdin.buffer.readline())"
                result = subprocess.run([str(target), sys.executable, '-c', child],
                                        input='中文 MCP 管道\n'.encode('utf-8'),
                                        capture_output=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, '中文 MCP 管道\n'.encode('utf-8'))


if __name__ == '__main__':
    unittest.main()
