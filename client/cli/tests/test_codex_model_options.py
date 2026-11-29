import json
import tempfile
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1] / 'taskd_app'
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from taskd.executors.codex import CodexExecutor


class CodexModelAndSlimmingTest(unittest.TestCase):
    def test_discovers_models_and_slims_desktop_bloat(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / 'config.toml').write_text('''
model = "gpt-6.2-sol"
model_reasoning_effort = "high"
hooks = true
[mcp_servers.anet]
command = "anet"
[mcp_servers.eps]
command = "python"
[mcp_servers.node_repl]
command = "node_repl.exe"
[plugins."browser@openai-bundled"]
enabled = true
[plugins."pdf@openai-primary-runtime"]
enabled = true
[plugins."my-custom@local"]
enabled = true
''', encoding='utf-8')
            (home / 'models_cache.json').write_text(json.dumps({
                'models': [
                    {'slug': 'gpt-6.2-sol', 'display_name': 'GPT-6.2-Sol', 'visibility': 'list',
                     'supported_reasoning_levels': [{'effort': 'low'}, {'effort': 'medium'}, {'effort': 'high'}, {'effort': 'xhigh'}]},
                    {'slug': 'gpt-6.2-astra', 'display_name': 'GPT-6.2-Astra', 'visibility': 'list',
                     'supported_reasoning_levels': [{'effort': 'low'}, {'effort': 'medium'}, {'effort': 'high'}]},
                    {'slug': 'codex-hidden', 'display_name': 'Hidden', 'visibility': 'hide'},
                ]
            }), encoding='utf-8')

            ex = CodexExecutor(command='codex', sandbox='danger-full-access', codex_home=str(home))
            opts = ex.model_options()
            self.assertEqual(opts['default_model'], 'gpt-6.2-sol')
            self.assertEqual(opts['default_effort'], 'medium')
            self.assertEqual([m['id'] for m in opts['available']], ['gpt-6.2-sol', 'gpt-6.2-astra'])

            argv_default = ex.argv(work_dir=home, out_file=home / 'out.txt')
            joined = ' '.join(argv_default)
            self.assertIn('model_reasoning_effort="medium"', joined)
            self.assertIn('mcp_servers.node_repl.enabled=false', joined)
            self.assertIn('plugins."browser@openai-bundled".enabled=false', joined)
            self.assertIn('plugins."pdf@openai-primary-runtime".enabled=false', joined)
            self.assertNotIn('my-custom@local', joined)
            self.assertNotIn('mcp_servers.eps.enabled=false', joined)

            argv_override = ex.argv(work_dir=home, out_file=home / 'out.txt',
                                    session='sess-123', model_override='gpt-6.2-astra', reasoning_effort='low')
            self.assertIn('gpt-6.2-astra', argv_override)
            self.assertIn('model_reasoning_effort="low"', ' '.join(argv_override))

            with self.assertRaises(ValueError):
                ex.argv(work_dir=home, out_file=home / 'out.txt', model_override='nonexistent-model')


if __name__ == '__main__':
    unittest.main()
