import argparse
import getpass
import json
import os
from pathlib import Path
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
from urllib.error import URLError

from . import __version__
from .backend import execute
from .i18n import ZhArgumentParser
from .native import discover, install

DEFAULT_PORTAL = 'https://124.222.173.36:8888'
HARNESSES = ('codex', 'claude_code', 'workbuddy', 'deepseek_harness')
NAMES = dict(zip(HARNESSES, ('Codex', 'Claude Code', 'WorkBuddy', 'DeepSeek Harness')))
# Portal-side executors accepted at enrollment; mirrors
# anet_harnesses.receiver_config.PORTAL_EXECUTORS values.
EXECUTORS = ('codex', 'claude', 'deepseek')
EXECUTOR_NAMES = {'codex': 'Codex', 'claude': 'Claude Code', 'deepseek': 'DeepSeek Harness'}
EFFORTS = ('auto', 'low', 'medium', 'high', 'xhigh')
VERSION_PATTERN = r'[0-9]+\.[0-9]+\.[0-9]+(?:-preview\.[0-9]+)?'
LAUNCHER_MARKER = '# ANet Config managed launcher'

# Exit codes (documented in README.txt).
EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_AUTH = 3
EXIT_NETWORK = 4
EXIT_CONFIG = 5
EXIT_INTERRUPTED = 130

AUTH_CODES = {'login_failed', 'login_invalid', 'portal_auth_failed', 'credential_invalid', 'credential_unavailable',
              'account_mismatch', 'no_saved_connection', 'pair_credential_required', 'pair_credential_expired',
              'not_logged_in'}
NETWORK_CODES = {'portal_unavailable', 'portal_connection_unverified', 'portal_response_invalid',
                 'portal_response_too_large', 'portal_redirect_refused', 'pair_protocol_unavailable',
                 'enrollment_unverified', 'enrollment_not_supported'}
CONFIG_CODES = {'portal_invalid', 'existing_identity_preserved', 'existing_portal_preserved', 'existing_hub_preserved',
                'existing_connection_preserved', 'existing_peer_policy_preserved', 'existing_executor_preserved',
                'runtime_schema_invalid', 'runtime_path_invalid', 'runtime_node_mismatch', 'profile_restore_pending'}

STATE_LABELS = {
    'connected': '已连接', 'installed': '安装完成', 'reused': '已复用原来的 ANet 程序',
    'ready': '已就绪', 'needs_setup': '需要设置', 'not_logged_in': '尚未登录',
    'signed_in': '已登录', 'signed_out': '已退出登录', 'configured': '已配置',
    'not_configured': '尚未配置', 'unconfigured': '尚未连接', 'conflict': '现有配置需要检查',
    'disabled': '已停用', 'update_available': '配置可更新', 'running': '运行中',
    'stopped': '已停止', 'stopping': '正在停止', 'missing': '尚未安装',
    'not_installed': '尚未安装', 'needs_login': '请在智能体软件中登录',
    'unavailable': '暂不可用', 'not_enabled': '尚未开启', 'prepared': '等待确认',
    'testing': '正在自检', 'needs_test': '需要自检', 'needs_attention': '需要处理',
    'error': '操作未完成', 'failed': '操作未完成', 'unknown': '状态待确认',
    'unverified': '结果尚未确认', 'verified': '连接已验证',
    'updated': '已更新', 'uninstalled': '已卸载', 'cancelled': '已取消',
}
OK_STATES = {'connected', 'installed', 'reused', 'ready', 'signed_in', 'configured', 'running', 'verified',
             'updated', 'uninstalled'}
FAIL_STATES = {'error', 'failed'}
SECTION_LABELS = {
    'account': '账户', 'configuration': '配置', 'connection': '连接', 'companion': '协作服务',
    'workspace': '工作目录', 'workspaces': '已登记工作目录', 'agents': '智能体软件', 'harnesses': '智能体软件', 'service': '服务',
    'receiver': '接收任务', 'profiles': '角色画像', 'profile': '角色画像', 'node': '节点',
}
FIELD_LABELS = {'portal': '门户', 'url': '门户', 'username': '账户', 'workspace': '工作目录', 'path': '目录',
                'binary': 'ANet 程序', 'version': '版本', 'prefix': '安装目录'}
HIDDEN_KEYS = ('schema', 'message', 'reason', 'summary', 'state', 'ok', 'detail', 'detail_check', 'binary_resolution', 'code', 'saved_workspace')

COLOR = False


class UsageError(ValueError):
    """Missing or invalid user input; exits with EXIT_USAGE."""


class ConfigError(ValueError):
    """Local configuration problem; exits with EXIT_CONFIG."""


def color_enabled(no_color=False, stream=None):
    stream = sys.stdout if stream is None else stream
    if no_color or os.environ.get('NO_COLOR') or os.environ.get('TERM') == 'dumb':
        return False
    isatty = getattr(stream, 'isatty', None)
    return bool(isatty and isatty())


def paint(text, code):
    return '\033[' + code + 'm' + text + '\033[0m' if COLOR else text


def symbol(state):
    if state in OK_STATES:
        return paint('✓', '32')
    if state in FAIL_STATES:
        return paint('✗', '31')
    if state:
        return paint('!', '33')
    return ''


def heading(text):
    return paint(text, '1;36')


def parser():
    p = ZhArgumentParser(prog='anet-config', description='ANet · 连接账户、配置智能体和检查服务。任务请在智能体软件中发起。',
                         epilog='退出码：0 成功；1 操作未完成；2 参数或输入有误；3 需要登录或账户核验失败；4 网络或门户不可用；5 本机配置需要处理。')
    p.add_argument('--version', action='version', version='ANet Config ' + __version__, help='显示版本号并退出')
    p.add_argument('--data-dir', type=Path, default=Path(os.environ.get('ANET_DATA_DIR', Path.home() / '.anet')), help='ANet 数据目录')
    p.add_argument('--anet-binary', help='指定已有的 ANet 程序')
    p.add_argument('--runtime', type=Path, help=argparse.SUPPRESS)
    p.add_argument('--json', action='store_true', help='输出机器可读结果')
    p.add_argument('--no-color', action='store_true', help='关闭彩色输出（也可设置 NO_COLOR 环境变量；非终端输出时自动关闭）')
    sub = p.add_subparsers(dest='command', required=True, metavar='命令')
    for name, help_text in [('setup', '首次设置'), ('login', '登录 ANet 账户并连接本机')]:
        s = sub.add_parser(name, help=help_text)
        s.add_argument('--portal', default=DEFAULT_PORTAL, help='门户地址')
        s.add_argument('--username', help='账户名；未提供时交互输入')
        s.add_argument('--password-stdin', action='store_true', help='从标准输入读取密码，用于自动化')
        s.add_argument('--name', default=socket.gethostname(), help='设备显示名称')
        s.add_argument('--executor', choices=EXECUTORS, help='门户中此设备使用的执行器（默认 codex）')
        if name == 'setup':
            s.add_argument('--workspace', type=Path, help='智能体工作目录')
            s.add_argument('--agents', nargs='+', choices=HARNESSES, help='要接入的智能体软件')
    sub.add_parser('status', help='显示连接与软件状态')
    sub.add_parser('doctor', help='检查服务并说明需要处理的问题')
    sub.add_parser('logout', help='退出本地账户显示，保留设备连接')
    agents = sub.add_parser('agents', help='查看或接入智能体软件')
    agents.add_argument('operation', nargs='?', choices=('list', 'connect', 'verify'), default='list')
    agents.add_argument('harness', nargs='?', choices=HARNESSES)
    workspace = sub.add_parser('workspace', help='查看或管理多项目工作目录')
    workspace.add_argument('path', type=Path, nargs='?', help='直接设置默认工作目录路径，或配合 --add 添加项目文件夹')
    workspace.add_argument('--add', action='store_true', help='将路径添加进工作目录列表（默认不强制覆盖原默认项，除非同时传 --set-default）')
    workspace.add_argument('--name', help='项目目录显示名称（如 前端仓库）')
    workspace.add_argument('--auto-children', action=argparse.BooleanOptionalAction, default=None, help='自动识别该父目录下的子项目文件夹')
    workspace.add_argument('--default', dest='default_ws', help='将指定工作目录标识或路径设为默认')
    workspace.add_argument('--remove', dest='remove_ws', help='移除指定工作目录标识')
    service = sub.add_parser('service', help='管理本机 ANet 服务')
    service.add_argument('operation', choices=('status', 'start', 'stop'), default='status', nargs='?')
    receiver = sub.add_parser('receiver', help='设置此设备接收获授权的协作任务')
    receiver.add_argument('operation', choices=('status', 'prepare', 'enable'), default='status', nargs='?')
    receiver.add_argument('--harness', choices=HARNESSES, help='用于接收任务的软件')
    receiver.add_argument('--workspace', type=Path, help='任务工作目录')
    receiver.add_argument('--username', help='开启时用于核验账户归属')
    receiver.add_argument('--password-stdin', action='store_true', help='从标准输入读取门户密码')
    profiles = sub.add_parser('profiles', help='查看或管理本机多智能体端点与角色画像')
    profiles.add_argument('operation', choices=('list', 'save', 'remove', 'enable', 'disable', 'toggle'), default='list', nargs='?',
                          help='list 查看；save 保存；remove 移除；enable / disable 启用或停用；toggle 按 --enabled/--no-enabled 设置（兼容旧用法）')
    profiles.add_argument('target', nargs='?', metavar='ID', help='要操作的角色标识，等同于 --id')
    profiles.add_argument('--id', dest='profile_id', help='角色标识（如 frontend-ui）')
    profiles.add_argument('--name', help='角色显示名称（如 前端交互专员）')
    profiles.add_argument('--harness', choices=('codex', 'claude_code', 'deepseek_harness'), default='codex', help='绑定的智能体软件')
    profiles.add_argument('--model', default='', help='默认模型名称')
    profiles.add_argument('--effort', choices=EFFORTS, default='', help='默认推理强度；auto 按任务自动选择')
    profiles.add_argument('--workspace', type=Path, help='专属工作目录')
    profiles.add_argument('--prompt', default='', help='角色职责与行为边界说明')
    profiles.add_argument('--enabled', action=argparse.BooleanOptionalAction, default=True, help='是否启用该角色端点')
    sub.add_parser('install-node', help='安装签名验证后的 ANet 节点；复用已有程序')
    update = sub.add_parser('update', help='下载并安装指定版本的 ANet Config')
    update.add_argument('--version', dest='target_version', metavar='版本号', help='要安装的版本，例如 0.3.0-preview.3')
    update.add_argument('--portal', help='门户地址；默认使用已登录的门户')
    update.add_argument('--prefix', type=Path, default=Path.home() / '.local', help='安装目录（默认 ~/.local）')
    uninstall = sub.add_parser('uninstall', help='卸载 ANet Config 程序，保留节点身份和连接')
    uninstall.add_argument('--prefix', type=Path, default=Path.home() / '.local', help='安装目录（默认 ~/.local）')
    uninstall.add_argument('--yes', '-y', action='store_true', help='不再确认，直接卸载')
    rpc = sub.add_parser('rpc')
    sub._choices_actions = [action for action in sub._choices_actions if action.dest != 'rpc']  # internal; hidden from help
    rpc.add_argument('--runtime', type=Path, default=argparse.SUPPRESS)
    rpc.add_argument('--loop', action='store_true', default=False, help=argparse.SUPPRESS)
    for child in sub.choices.values():
        child.add_argument('--json', action='store_true', default=argparse.SUPPRESS, help='输出机器可读结果')
        child.add_argument('--no-color', action='store_true', default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    return p


def context(args, resolve=True):
    if args.runtime:
        value = json.loads(args.runtime.read_text(encoding='utf-8-sig'))
        if value.get('schema') != 'anet-desktop-runtime/1':
            raise ConfigError('运行配置格式不正确。')
        return value
    root = args.data_dir.expanduser().absolute()
    value = {'schema': 'anet-desktop-runtime/1', 'anet_root': str(root), 'node_root': str(root / 'taskd'),
            'anet_binary': str(args.anet_binary) if args.anet_binary else '', 'python_exe': sys.executable,
            'harness_root': str(Path(__file__).resolve().parent.parent),
            'persistent_root': str(root / 'client'), 'harness_config_path': str(root / 'client/harness-config.json')}
    if not resolve:
        return value
    from .binary import resolved_context
    return resolved_context(value)[0]


def prompt(label, default=None):
    if not sys.stdin.isatty():
        raise UsageError('非交互运行请提供 ' + label + '。')
    value = input(label + (' [' + str(default) + ']' if default else '') + '：').strip()
    return value or default or ''


def warn(message):
    print(paint('!', '33') + ' ' + message, file=sys.stderr)


def choose_executor(default='codex'):
    options = '  '.join(str(i) + ' ' + EXECUTOR_NAMES[e] for i, e in enumerate(EXECUTORS, 1))
    print('门户执行器：' + options)
    while True:
        value = prompt('输入执行器编号或名称', str(EXECUTORS.index(default) + 1))
        if value in EXECUTORS:
            return value
        if value.isdigit() and 1 <= int(value) <= len(EXECUTORS):
            return EXECUTORS[int(value) - 1]
        warn('无法识别“' + value + '”。请输入 1-' + str(len(EXECUTORS)) + ' 的编号，直接回车使用 ' + EXECUTOR_NAMES[default] + '。')


def choose_agents():
    print('可接入：' + '  '.join(str(i) + ' ' + NAMES[h] for i, h in enumerate(HARNESSES, 1)))
    while True:
        tokens = prompt('输入软件编号，以空格分隔；直接回车稍后配置').replace(',', ' ').replace('，', ' ').split()
        picked, bad = [], []
        for token in tokens:
            if token in HARNESSES:
                picked.append(token)
            elif token.isdigit() and 1 <= int(token) <= len(HARNESSES):
                picked.append(HARNESSES[int(token) - 1])
            else:
                bad.append(token)
        if not bad:
            return picked
        warn('无法识别编号：' + ' '.join(bad) + '。请输入 1-' + str(len(HARNESSES)) + ' 的编号，例如 1 3；直接回车跳过。')


def choose_workspace(given):
    """Create the workspace folder; interactively re-prompt instead of aborting setup."""
    interactive = sys.stdin.isatty()
    workspace = given
    if not workspace:
        if not interactive:
            return None
        workspace = Path(prompt('工作目录', Path.home() / 'ANetWork'))
    while True:
        path = workspace.expanduser().absolute()
        try:
            path.mkdir(parents=True, exist_ok=True)
            return path
        except OSError:
            if not interactive:
                raise ConfigError('无法创建工作目录：' + str(path))
            warn('无法创建工作目录：' + str(path) + '。请换一个目录，直接回车跳过。')
            value = prompt('工作目录')
            if not value:
                return None
            workspace = Path(value)


def login_request(args):
    if args.command == 'setup' and sys.stdin.isatty() and args.portal == DEFAULT_PORTAL:
        args.portal = prompt('门户地址', args.portal)
    executor = getattr(args, 'executor', None)
    if not executor:
        executor = choose_executor() if args.command == 'setup' and sys.stdin.isatty() else 'codex'
    username = args.username or prompt('账户名')
    if args.password_stdin:
        password = sys.stdin.readline(8193).rstrip('\r\n')
    else:
        if not sys.stdin.isatty():
            raise UsageError('非交互运行请用 --password-stdin，密码不要放进命令参数。')
        password = getpass.getpass('密码：')
    if not username or not password or len(password) > 8192:
        raise UsageError('请输入有效的账户名和密码。')
    return {'action': 'account.login', 'portal': args.portal, 'username': username,
            'password': password, 'name': args.name, 'executor': executor}


def successful(result):
    if isinstance(result, list):
        return all(successful(item) for item in result)
    if not isinstance(result, dict):
        return True
    if result.get('ok') is False or result.get('state') in ('error', 'failed', 'needs_attention'):
        return False
    return all(successful(item) for item in result.values() if isinstance(item, (dict, list)))


def _failure_markers(result, found):
    if isinstance(result, list):
        for item in result:
            _failure_markers(item, found)
    elif isinstance(result, dict):
        for key in ('code', 'state'):
            if isinstance(result.get(key), str):
                found.add(result[key])
        for item in result.values():
            if isinstance(item, (dict, list)):
                _failure_markers(item, found)
    return found


def exit_code(result):
    """Map a backend result to a documented exit code."""
    if successful(result):
        return EXIT_OK
    markers = _failure_markers(result, set())
    if markers & AUTH_CODES:
        return EXIT_AUTH
    if markers & NETWORK_CODES:
        return EXIT_NETWORK
    if markers & CONFIG_CODES or 'conflict' in markers:
        return EXIT_CONFIG
    return EXIT_ERROR


def error_exit_code(error):
    if isinstance(error, UsageError):
        return EXIT_USAGE
    from .binary import BinaryResolutionError
    if isinstance(error, (ConfigError, BinaryResolutionError)):
        return EXIT_CONFIG
    if isinstance(error, (ConnectionError, TimeoutError, socket.timeout, URLError, ssl.SSLError)):
        return EXIT_NETWORK
    return EXIT_ERROR


def _headline(value):
    for key in ('message', 'reason', 'summary', 'detail_check', 'detail'):
        if isinstance(value.get(key), str) and value[key]:
            return value[key]
    if value.get('state'):
        return STATE_LABELS.get(value['state'], value['state'])
    return ''


def _line(indent, state, text):
    mark = symbol(state)
    print(' ' * indent + (mark + ' ' if mark else '') + text)


def display(value, as_json=False, indent=0):
    """Print a result as grouped, indented sections (or unchanged JSON)."""
    if as_json:
        print(json.dumps(value, ensure_ascii=False))
        return
    if not isinstance(value, dict):
        print(' ' * indent + str(value))
        return
    text = _headline(value)
    if text:
        _line(indent, value.get('state'), text)
    inner = indent + 2 if text else indent
    for key, item in value.items():
        if key in HIDDEN_KEYS:
            continue
        if isinstance(item, list):
            if not item:
                continue
            print(' ' * inner + heading(SECTION_LABELS.get(key, key) + '：'))
            for row in item:
                if isinstance(row, dict):
                    if key == 'workspaces' and row.get('path'):
                        tags = []
                        if row.get('is_default'):
                            tags.append('默认')
                        if row.get('auto_children'):
                            tags.append('含子项目发现')
                        if row.get('auto_discovered'):
                            tags.append('自动发现')
                        suffix = ('（' + ' · '.join(tags) + '）') if tags else ''
                        _line(inner + 2, 'ready' if row.get('exists', True) else 'needs_attention',
                              f"{row.get('name') or row.get('id')} [{row.get('id')}] · {row.get('path')}{suffix}")
                    else:
                        description = row.get('message') or row.get('reason') or row.get('detail') or STATE_LABELS.get(row.get('state'), row.get('state', ''))
                        name = row.get('name') or NAMES.get(row.get('harness') or row.get('id'), row.get('id') or key)
                        _line(inner + 2, row.get('state'), str(name) + ' · ' + str(description))
                else:
                    print(' ' * (inner + 2) + str(row))
        elif isinstance(item, dict):
            if not any(k not in ('schema', 'binary_resolution') for k in item):
                continue
            print(' ' * inner + heading(SECTION_LABELS.get(key, key) + '：'))
            display(item, indent=inner + 2)
        elif key in FIELD_LABELS and item not in (None, ''):
            print(' ' * inner + FIELD_LABELS[key] + '：' + str(item))


def saved_portal(data_dir):
    try:
        value = json.loads((Path(data_dir).expanduser() / 'portal/account.json').read_text(encoding='utf-8'))
        return value.get('portal') or ''
    except (OSError, ValueError, AttributeError):
        return ''


def update(args):
    """Re-run the published bootstrap installer for an explicit version.

    The portal has no "latest version" endpoint, so --version is required.
    """
    portal = (args.portal or saved_portal(args.data_dir) or DEFAULT_PORTAL).rstrip('/')
    version = (args.target_version or '').strip()
    if not version:
        raise UsageError('当前版本 ' + __version__ + '。暂不能自动查询最新版本：请在门户下载页（' + portal +
                         '）查看版本号，然后运行 anet-config update --version 版本号。')
    if not re.fullmatch(VERSION_PATTERN, version):
        raise UsageError('版本号格式无效，例如 0.3.0-preview.3。')
    prefix = args.prefix.expanduser().absolute()
    if version == __version__:
        return {'state': 'ready', 'message': '已安装 ' + version + '，无需更新。', 'version': version}
    if not portal.startswith('https://'):
        raise UsageError('门户地址必须使用 HTTPS。')
    base = portal + '/downloads/anet-config/' + version
    from .native import download
    script = download(base + '/install-anet.sh', 1024 * 1024)
    folder = Path(tempfile.mkdtemp(prefix='anet-config-update-'))
    try:
        target = folder / 'install-anet.sh'
        target.write_bytes(script)
        if not args.json:
            print('正在安装 ANet Config ' + version + ' …')
        completed = subprocess.run(['sh', str(target), '--prefix', str(prefix), '--base-url', base],
                                   stdout=sys.stderr if args.json else None)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    if completed.returncode != 0:
        return {'state': 'error', 'message': '更新未完成，原版本仍可使用。请检查上方提示后重试。', 'version': version}
    return {'state': 'updated', 'message': '已更新到 ' + version + '。', 'version': version, 'prefix': str(prefix)}


def uninstall(args):
    prefix = args.prefix.expanduser().absolute()
    launcher = prefix / 'bin/anet-config'
    library = prefix / 'lib/anet-config'
    data_dir = str(args.data_dir.expanduser())
    targets = []
    if launcher.is_symlink() or launcher.is_file():
        try:
            managed = not launcher.is_symlink() and LAUNCHER_MARKER in launcher.read_text(encoding='utf-8', errors='replace')
        except OSError:
            managed = False
        if not managed:
            raise ConfigError(str(launcher) + ' 不是 ANet Config 安装的命令，未删除。')
        targets.append(launcher)
    if library.is_symlink():
        raise ConfigError('安装目录不能经过符号链接：' + str(library))
    if library.is_dir():
        targets.append(library)
    if not targets:
        return {'state': 'not_installed', 'message': '在 ' + str(prefix) + ' 中未找到 ANet Config。', 'prefix': str(prefix)}
    if not args.yes:
        if not sys.stdin.isatty():
            raise UsageError('非交互运行请加 --yes 确认卸载。')
        print('将删除：')
        for path in targets:
            print('  ' + str(path))
        print('保留：' + data_dir + ' 中的身份、连接和记录，以及智能体软件中的 MCP 配置。')
        if input('确认卸载？[y/N]：').strip().lower() not in ('y', 'yes', '是'):
            return {'state': 'cancelled', 'message': '已取消卸载。'}
    for path in targets:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()
    return {'state': 'uninstalled', 'message': '已卸载 ANet Config；' + data_dir + ' 中的数据已保留。', 'prefix': str(prefix)}


def main(argv=None):
    global COLOR
    args = parser().parse_args(argv)
    COLOR = not args.json and color_enabled(args.no_color)
    try:
        if args.command in ('update', 'uninstall'):
            result = (update if args.command == 'update' else uninstall)(args)
            display(result, args.json)
            return exit_code(result)
        # Usage problems are reported before resolving the runtime.
        if args.command == 'agents' and args.operation != 'list' and not args.harness:
            raise UsageError('请指定要接入或检查的软件。')
        if args.command == 'receiver' and args.operation != 'status' and not args.harness:
            raise UsageError('请用 --harness 选择接收任务的软件。')
        ctx = context(args, resolve=args.command not in ('profiles',))
        if args.command == 'rpc':
            if getattr(args, 'loop', False):
                in_buf = getattr(sys.stdin, 'buffer', None)
                out_buf = getattr(sys.stdout, 'buffer', None)
                while True:
                    raw_line = in_buf.readline(262145) if in_buf is not None else sys.stdin.readline(262145)
                    if not raw_line:
                        break
                    if len(raw_line) > 262144:
                        res = {'ok': False, 'state': 'error', 'message': '配置请求过大。'}
                    else:
                        try:
                            if isinstance(raw_line, bytes):
                                try:
                                    line = raw_line.decode('utf-8-sig').strip()
                                except UnicodeDecodeError:
                                    line = raw_line.decode('gb18030', errors='strict').strip()
                            else:
                                line = raw_line.strip()
                            if not line:
                                continue
                            req = json.loads(line.lstrip('\ufeff'))
                            if not isinstance(req, dict):
                                raise ValueError('配置请求格式不正确。')
                            res = execute(req, ctx)
                        except Exception as err:
                            msg = (str(err) if isinstance(err, ValueError) and not isinstance(err, UnicodeError)
                                   else '请求编码或格式无效，请重试。' if isinstance(err, UnicodeError)
                                   else '操作未完成，请重试。')
                            res = {'ok': False, 'state': 'error', 'message': msg}
                    payload = json.dumps(res, ensure_ascii=False) + '\n'
                    if out_buf is not None:
                        out_buf.write(payload.encode('utf-8'))
                        out_buf.flush()
                    else:
                        sys.stdout.write(payload)
                        sys.stdout.flush()
                return 0
            raw = sys.stdin.buffer.read(65537)
            if len(raw) > 65536:
                raise ValueError('配置请求过大。')
            request = json.loads(raw.decode('utf-8-sig'))
            if not isinstance(request, dict):
                raise ValueError('配置请求格式不正确。')
            result = execute(request, ctx)
            display(result, True)
            return 0 if successful(result) else 1
        if args.command in ('install-node', 'setup'):
            result = install(args.data_dir, explicit=ctx.get('anet_binary') or args.anet_binary)
            ctx['anet_binary'] = result['binary']
            if args.command == 'install-node':
                display(result, args.json)
                return exit_code(result)
        if args.command in ('login', 'setup'):
            request = login_request(args)
            try:
                result = execute(request, ctx)
            finally:
                request['password'] = ''
            if args.command == 'setup' and successful(result):
                results = {'account': result}
                workspace = choose_workspace(args.workspace)
                if workspace:
                    results['workspace'] = execute({'action': 'config.workspace', 'path': str(workspace)}, ctx)
                agents = args.agents
                if not agents and sys.stdin.isatty():
                    agents = choose_agents()
                if agents:
                    results['agents'] = [execute({'action': 'config.connect', 'harness': h}, ctx) for h in dict.fromkeys(agents)]
                results['service'] = execute({'action': 'config.service', 'operation': 'start'}, ctx)
                result = results
                if not args.json:
                    print(heading('设置结果：'))
            display(result, args.json)
        elif args.command == 'status':
            result = {'account': execute({'action': 'account.status'}, ctx), 'configuration': execute({'action': 'config.status'}, ctx)}
            display(result, args.json)
        elif args.command == 'profiles':
            operation = 'toggle' if args.operation in ('enable', 'disable') else args.operation
            req = {'action': 'config.profiles', 'operation': operation}
            profile_id = args.target or args.profile_id
            if args.target and args.profile_id and args.target != args.profile_id:
                raise UsageError('角色标识与 --id 不一致。')
            if profile_id:
                req['id'] = profile_id
            elif args.operation in ('remove', 'enable', 'disable', 'toggle'):
                raise UsageError('请指定角色标识，例如 anet-config profiles ' + args.operation + ' frontend-ui。')
            if args.name:
                req['name'] = args.name
            if args.operation == 'save':
                req.update({
                    'harness': args.harness,
                    'model': args.model,
                    'reasoning_effort': args.effort,
                    'workspace': str(args.workspace.expanduser().absolute()) if args.workspace else '',
                    'role_prompt': args.prompt,
                    'enabled': bool(args.enabled),
                })
            elif args.operation in ('enable', 'disable'):
                req['enabled'] = args.operation == 'enable'
            elif args.operation == 'toggle':
                req['enabled'] = bool(args.enabled)
            result = execute(req, ctx)
            display(result, args.json)
        elif args.command == 'receiver':
            request = {'action': 'config.receiver', 'operation': 'status' if args.operation == 'status' else 'prepare'}
            if args.operation != 'status':
                if not args.harness:
                    raise UsageError('请用 --harness 选择接收任务的软件。')
                request['harness'] = args.harness
                if args.workspace:
                    request['workspace'] = str(args.workspace.expanduser().absolute())
            result = execute(request, ctx)
            if args.operation == 'enable' and successful(result) and result.get('plan_id'):
                if not args.json:
                    print('开启接收任务将运行一次简短模型自检；原有软件权限仍然有效。')
                username = args.username or prompt('门户账户名')
                password = sys.stdin.readline(8193).rstrip('\r\n') if args.password_stdin else getpass.getpass('门户密码：') if sys.stdin.isatty() else ''
                if not username or not password:
                    raise UsageError('开启接收任务需要门户账户和密码；自动化请使用 --password-stdin。')
                enable = {'action': 'account.enable_receiver', 'plan_id': result['plan_id'], 'confirm': True,
                          'username': username, 'password': password}
                try:
                    result = execute(enable, ctx)
                finally:
                    enable['password'] = ''; password = None
            display(result, args.json)
        else:
            requests = {'doctor': {'action': 'config.doctor'}, 'logout': {'action': 'account.logout'},
                        'service': {'action': 'config.service', 'operation': getattr(args, 'operation', 'status')},
                        'workspace': {'action': 'config.workspace'}}
            if args.command == 'agents':
                if args.operation != 'list' and not args.harness:
                    raise UsageError('请指定要接入或检查的软件。')
                request = {'action': 'config.status' if args.operation == 'list' else 'config.' + args.operation, 'harness': args.harness}
            else:
                request = dict(requests[args.command])
                if args.command == 'workspace':
                    if getattr(args, 'remove_ws', None):
                        request.update(operation='remove', id=args.remove_ws)
                    elif getattr(args, 'default_ws', None):
                        request.update(operation='set_default', id=args.default_ws)
                    elif args.path:
                        request['path'] = str(args.path.expanduser().absolute())
                        request['operation'] = 'add' if getattr(args, 'add', False) else 'save'
                        request['set_default'] = not getattr(args, 'add', False)
                        if getattr(args, 'name', None):
                            request['name'] = args.name
                        if getattr(args, 'auto_children', None) is not None:
                            request['auto_children'] = bool(args.auto_children)
            result = execute(request, ctx)
            display(result, args.json)
        return exit_code(result)
    except (KeyboardInterrupt, EOFError):
        print('已退出设置。', file=sys.stderr)
        return EXIT_INTERRUPTED
    except Exception as error:
        # Backend error messages must be safe public codes; never echo requests.
        code = error_exit_code(error)
        message = (str(error) if isinstance(error, ValueError) and not isinstance(error, UnicodeError)
                   else '无法连接门户或下载服务，请检查网络和门户地址后重试。' if code == EXIT_NETWORK
                   else '操作未完成，请运行 anet-config doctor 检查。')
        if args.json or args.command == 'rpc':
            print(json.dumps({'ok': False, 'state': 'error', 'message': message}, ensure_ascii=False))
        else:
            print(paint('✗', '31') + ' ' + message, file=sys.stderr)
        return EXIT_ERROR if args.command == 'rpc' else code


if __name__ == '__main__':
    sys.exit(main())
