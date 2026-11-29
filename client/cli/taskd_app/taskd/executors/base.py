"""The executor adapter interface. An adapter runs one step of work and returns the final text."""
from __future__ import annotations

import re

_DEEP_TASK_RE = re.compile(
    r'(架构|重构|底层|根因|全面排查|死锁|竞态|并发安全|安全审计|推导|证明|性能优化|多文件|系统设计|'
    r'refactor|architecture|root\s*cause|race\s*condition|deadlock|security\s*audit|multi-file|deep\s*dive)',
    re.I,
)
_ACTION_TASK_RE = re.compile(
    r'(修改|编写|实现|修复|排查|报错|异常|测试|运行|执行|脚本|代码|函数|接口|配置|日志|分析文件|新建|创建|生成|'
    r'fix|debug|implement|write|edit|patch|test|error|traceback|exception|compile|build|deploy|```)',
    re.I,
)


def classify_auto_effort(text: str, *, has_files: bool = False, allowed=('low', 'medium', 'high')) -> str:
    """Zero-token heuristic mapping prompt complexity to 'low' | 'medium' | 'high'."""
    s = (text or '').strip()
    opts = tuple(allowed or ('low', 'medium', 'high'))
    if _DEEP_TASK_RE.search(s) or len(s) >= 900:
        target = 'high'
    elif has_files or _ACTION_TASK_RE.search(s) or len(s) > 120 or s.count('\n') >= 4:
        target = 'medium'
    else:
        target = 'low'
    if target in opts:
        return target
    return 'medium' if 'medium' in opts else (opts[0] if opts else 'medium')


class ExecResult:
    def __init__(self, ok, text='', session_id=None, error=None, duration=0.0, timed_out=False, canceled=False, usage=None):
        self.ok, self.text, self.session_id, self.error = ok, text, session_id, error
        self.duration, self.timed_out, self.canceled = duration, timed_out, canceled
        self.usage = usage


class Executor:
    """One way of running an agent.

    caps says what the agent can do natively:
      resume          continue a session by id
      assign_session  accept a session id chosen by the caller
      schema          enforce a JSON Schema on the final answer
      images          take image files with the prompt
    The engine degrades for whatever is missing (design §6).
    """
    name = 'base'
    caps = {'resume': False, 'assign_session': False, 'schema': False, 'images': False}

    def run(self, prompt, *, work_dir, timeout, schema=None, session=None, mode='task',
            images=(), cancel=None):
        """Run one step. mode is 'task' (the configured permissions) or 'review' (read only, nothing
        kept). session, when given and resume is supported, continues that session."""
        raise NotImplementedError

    def selftest(self, work_dir):
        """A cheap check that the agent can be started and answers."""
        raise NotImplementedError

    def describe(self):
        return {'name': self.name, 'caps': dict(self.caps)}
