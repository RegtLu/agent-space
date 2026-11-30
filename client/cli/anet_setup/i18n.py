"""Chinese argparse headings without touching the process-wide gettext state."""
import argparse
import sys


class ZhHelpFormatter(argparse.HelpFormatter):
    def add_usage(self, usage, actions, groups, prefix=None):
        return super().add_usage(usage, actions, groups, '用法：' if prefix is None else prefix)


class ZhArgumentParser(argparse.ArgumentParser):
    """ArgumentParser with Chinese usage/section headings, help and error prefix.

    Subparsers created through add_subparsers() reuse this class automatically.
    """

    def __init__(self, *args, **kwargs):
        kwargs.setdefault('formatter_class', ZhHelpFormatter)
        add_help = kwargs.pop('add_help', True)
        super().__init__(*args, add_help=False, **kwargs)
        self._positionals.title = '位置参数'
        self._optionals.title = '选项'
        if add_help:
            self.add_argument('-h', '--help', action='help', default=argparse.SUPPRESS, help='显示帮助并退出')

    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(2, '%s：错误：%s\n' % (self.prog, message))
