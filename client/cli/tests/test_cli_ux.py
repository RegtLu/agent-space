import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from anet_setup import __main__ as cli


class TtyInput(io.StringIO):
    def isatty(self):
        return True


class TtyOutput(io.StringIO):
    def isatty(self):
        return True


class PromptLoopTests(unittest.TestCase):
    def test_bad_agent_number_reprompts_instead_of_aborting(self):
        with patch.object(cli.sys, 'stdin', TtyInput()), patch('builtins.input', side_effect=['9 x', '1 3']):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(cli.choose_agents(), ['codex', 'workbuddy'])
        self.assertIn('无法识别编号：9 x', err.getvalue())

    def test_empty_agent_input_skips(self):
        with patch.object(cli.sys, 'stdin', TtyInput()), patch('builtins.input', side_effect=['']):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.choose_agents(), [])

    def test_executor_prompt_defaults_to_codex_and_reprompts(self):
        with patch.object(cli.sys, 'stdin', TtyInput()), patch('builtins.input', side_effect=['7', '']):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(cli.choose_executor(), 'codex')
        self.assertIn('无法识别', err.getvalue())
        with patch.object(cli.sys, 'stdin', TtyInput()), patch('builtins.input', side_effect=['2']):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.choose_executor(), 'claude')

    def test_setup_keeps_login_progress_after_bad_agent_number(self):
        calls = []

        def run(request, context):
            calls.append(request)
            return {'state': 'ready'}

        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(cli, 'context', return_value={}), \
                patch.object(cli, 'install', return_value={'state': 'reused', 'binary': '/bin/anet'}), \
                patch.object(cli, 'execute', side_effect=run), \
                patch.object(cli.sys, 'stdin', TtyInput('secret\n')), \
                patch('builtins.input', side_effect=['5', '2']):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                code = cli.main(['--data-dir', tmp, 'setup', '--portal', 'https://portal.example', '--username', 'me',
                                 '--password-stdin', '--executor', 'deepseek', '--workspace', str(Path(tmp) / 'work')])
        self.assertEqual(code, 0)
        self.assertEqual(calls[0]['action'], 'account.login')
        self.assertEqual(calls[0]['executor'], 'deepseek')
        self.assertEqual(calls[0]['password'], '')
        self.assertIn({'action': 'config.connect', 'harness': 'claude_code'}, calls)


class ExitCodeTests(unittest.TestCase):
    def test_result_codes(self):
        self.assertEqual(cli.exit_code({'state': 'ready'}), cli.EXIT_OK)
        self.assertEqual(cli.exit_code({'state': 'error', 'code': 'login_failed'}), cli.EXIT_AUTH)
        self.assertEqual(cli.exit_code({'account': {'state': 'error', 'code': 'portal_unavailable'}}), cli.EXIT_NETWORK)
        self.assertEqual(cli.exit_code({'state': 'error', 'code': 'existing_hub_preserved'}), cli.EXIT_CONFIG)
        self.assertEqual(cli.exit_code({'state': 'failed'}), cli.EXIT_ERROR)

    def test_exception_codes(self):
        from urllib.error import URLError
        self.assertEqual(cli.error_exit_code(cli.UsageError('x')), cli.EXIT_USAGE)
        self.assertEqual(cli.error_exit_code(cli.ConfigError('x')), cli.EXIT_CONFIG)
        self.assertEqual(cli.error_exit_code(URLError('down')), cli.EXIT_NETWORK)
        self.assertEqual(cli.error_exit_code(ValueError('x')), cli.EXIT_ERROR)

    def test_install_node_failure_is_nonzero(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(cli, 'context', return_value={}), \
                patch.object(cli, 'install', return_value={'state': 'error', 'binary': '', 'message': '失败'}):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(['--data-dir', tmp, 'install-node']), cli.EXIT_ERROR)

    def test_install_node_network_failure(self):
        from urllib.error import URLError
        with tempfile.TemporaryDirectory() as tmp, patch.object(cli, 'context', return_value={}), \
                patch.object(cli, 'install', side_effect=URLError('down')):
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli.main(['--data-dir', tmp, 'install-node']), cli.EXIT_NETWORK)

    def test_login_failure_is_auth_code(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(cli, 'context', return_value={}), \
                patch.object(cli, 'execute', return_value={'state': 'error', 'code': 'login_failed', 'message': '账户或密码不正确。'}), \
                patch.object(cli.sys, 'stdin', io.StringIO('pw\n')):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(['--data-dir', tmp, 'login', '--username', 'me', '--password-stdin']), cli.EXIT_AUTH)

    def test_missing_input_is_usage_code(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(['--data-dir', tmp, 'receiver', 'prepare']), cli.EXIT_USAGE)


class ProfilesTests(unittest.TestCase):
    def run_profiles(self, *argv):
        with tempfile.TemporaryDirectory() as tmp, patch.object(cli, 'execute', return_value={'ok': True}) as run:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                code = cli.main(['--data-dir', tmp, 'profiles', *argv, '--json'])
        return code, run

    def test_enable_and_disable(self):
        code, run = self.run_profiles('disable', 'frontend-ui')
        self.assertEqual(code, 0)
        self.assertEqual(run.call_args.args[0], {'action': 'config.profiles', 'operation': 'toggle', 'id': 'frontend-ui', 'enabled': False})
        code, run = self.run_profiles('enable', '--id', 'frontend-ui')
        self.assertEqual(run.call_args.args[0], {'action': 'config.profiles', 'operation': 'toggle', 'id': 'frontend-ui', 'enabled': True})

    def test_toggle_remains_compatible(self):
        code, run = self.run_profiles('toggle', '--id', 'frontend-ui', '--no-enabled')
        self.assertEqual(run.call_args.args[0]['enabled'], False)

    def test_enable_requires_id(self):
        code, run = self.run_profiles('enable')
        self.assertEqual(code, cli.EXIT_USAGE)
        run.assert_not_called()

    def test_effort_accepts_auto(self):
        args = cli.parser().parse_args(['profiles', 'save', '--id', 'a', '--effort', 'auto'])
        self.assertEqual(args.effort, 'auto')


class ColorTests(unittest.TestCase):
    def test_color_disabled_when_not_a_tty(self):
        with patch.dict(os.environ, {'TERM': 'xterm'}, clear=False):
            os.environ.pop('NO_COLOR', None)
            self.assertFalse(cli.color_enabled(False, io.StringIO()))
            self.assertTrue(cli.color_enabled(False, TtyOutput()))
            self.assertFalse(cli.color_enabled(True, TtyOutput()))
        with patch.dict(os.environ, {'NO_COLOR': '1'}):
            self.assertFalse(cli.color_enabled(False, TtyOutput()))

    def test_main_output_has_no_escape_codes_when_piped(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(cli, 'context', return_value={}), \
                patch.object(cli, 'execute', return_value={'state': 'ready', 'service': {'state': 'running'}}):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                cli.main(['--data-dir', tmp, 'status'])
        self.assertNotIn('\033[', out.getvalue())
        self.assertIn('✓', out.getvalue())

    def test_nested_sections_are_grouped_and_indented(self):
        result = {'account': {'state': 'signed_in', 'username': 'me'},
                  'configuration': {'state': 'needs_setup', 'service': {'state': 'running'}}}
        with patch.object(cli, 'COLOR', False), contextlib.redirect_stdout(io.StringIO()) as out:
            cli.display(result)
        lines = out.getvalue().splitlines()
        self.assertEqual(lines[0], '账户：')
        self.assertIn('  ✓ 已登录', lines)
        self.assertIn('    账户：me', lines)
        self.assertIn('配置：', lines)
        self.assertIn('  ! 需要设置', lines)
        self.assertIn('    服务：', lines)
        self.assertIn('      ✓ 运行中', lines)

    def test_color_codes_when_enabled(self):
        with patch.object(cli, 'COLOR', True), contextlib.redirect_stdout(io.StringIO()) as out:
            cli.display({'state': 'error'})
        self.assertIn('\033[31m✗', out.getvalue())


class UpdateUninstallTests(unittest.TestCase):
    def test_update_without_version_explains(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(cli.main(['--data-dir', tmp, 'update']), cli.EXIT_USAGE)
        self.assertIn('--version', err.getvalue())

    def test_update_runs_published_installer(self):
        class Done:
            returncode = 0
        with tempfile.TemporaryDirectory() as tmp, \
                patch('anet_setup.native.download', return_value=b'#!/bin/sh\n') as fetch, \
                patch.object(cli.subprocess, 'run', return_value=Done()) as run:
            with contextlib.redirect_stdout(io.StringIO()):
                code = cli.main(['--data-dir', tmp, 'update', '--version', '9.9.9', '--portal', 'https://portal.example',
                                 '--prefix', str(Path(tmp) / 'p')])
        self.assertEqual(code, 0)
        self.assertEqual(fetch.call_args.args[0], 'https://portal.example/downloads/anet-config/9.9.9/install-anet.sh')
        self.assertIn('https://portal.example/downloads/anet-config/9.9.9', run.call_args.args[0])

    def make_install(self, root, managed=True):
        (root / 'bin').mkdir(parents=True)
        (root / 'lib/anet-config/1.0.0').mkdir(parents=True)
        (root / 'bin/anet-config').write_text('#!/bin/sh\n' + (cli.LAUNCHER_MARKER + '\n' if managed else '') + 'exec x\n')

    def test_uninstall_with_yes_removes_program_and_keeps_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            prefix, data = Path(tmp) / 'p', Path(tmp) / 'data'
            data.mkdir()
            self.make_install(prefix)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(['--data-dir', str(data), 'uninstall', '--prefix', str(prefix), '--yes']), 0)
            self.assertFalse((prefix / 'bin/anet-config').exists())
            self.assertFalse((prefix / 'lib/anet-config').exists())
            self.assertTrue(data.exists())

    def test_uninstall_requires_confirmation_when_not_interactive(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(cli.sys, 'stdin', io.StringIO()):
            prefix = Path(tmp) / 'p'
            self.make_install(prefix)
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli.main(['uninstall', '--prefix', str(prefix)]), cli.EXIT_USAGE)
            self.assertTrue((prefix / 'bin/anet-config').exists())

    def test_uninstall_declined(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(cli.sys, 'stdin', TtyInput()), patch('builtins.input', return_value='n'):
            prefix = Path(tmp) / 'p'
            self.make_install(prefix)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(['uninstall', '--prefix', str(prefix)]), 0)
            self.assertTrue((prefix / 'lib/anet-config').exists())

    def test_uninstall_refuses_foreign_launcher(self):
        with tempfile.TemporaryDirectory() as tmp:
            prefix = Path(tmp) / 'p'
            self.make_install(prefix, managed=False)
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli.main(['uninstall', '--prefix', str(prefix), '--yes']), cli.EXIT_CONFIG)
            self.assertTrue((prefix / 'bin/anet-config').exists())


class LocalizationTests(unittest.TestCase):
    def test_help_headings_are_chinese(self):
        out = io.StringIO()
        cli.parser().print_help(out)
        text = out.getvalue()
        self.assertTrue(text.startswith('用法：'))
        self.assertIn('选项', text)
        self.assertNotIn('usage:', text)
        self.assertNotIn('optional arguments', text)
        self.assertNotIn('==SUPPRESS==', text)

    def test_executors_match_portal_executors(self):
        try:
            from anet_harnesses.receiver_config import PORTAL_EXECUTORS
        except ImportError:
            self.skipTest('runtime dependencies unavailable')
        self.assertEqual(set(cli.EXECUTORS), set(PORTAL_EXECUTORS.values()))


if __name__ == '__main__':
    unittest.main()
