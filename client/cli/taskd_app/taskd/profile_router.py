"""Dynamic multi-agent & Role Profile router for taskd and local collaboration.

Resolves a requested `profile` identifier (either a built-in harness like
`codex` / `claude_code` or a custom Role Profile from `<node>/client/profiles.json`)
to a live Executor instance plus its default model, effort, workspace, and role prompt.
"""
from __future__ import annotations

from pathlib import Path
import threading

from .executors.claude_cli import ClaudeCliExecutor
from .executors.codex import CodexExecutor


def _load_registry(anet_root: Path):
    try:
        from anet_harnesses.profiles import ProfileRegistry
        return ProfileRegistry({'anet_root': str(anet_root)})
    except Exception:
        return None


class ProfileRouter:
    def __init__(self, anet_root: Path, primary_executor=None, config: dict | None = None):
        self.anet_root = Path(anet_root)
        self.primary = primary_executor
        self.config = config or {}
        self._lock = threading.Lock()
        self._cache: dict[tuple[str, str], object] = {}

    def capabilities_profiles(self) -> list[dict]:
        reg = _load_registry(self.anet_root)
        if reg is None:
            return []
        try:
            return reg.public_capabilities_view()
        except Exception:
            return []

    def list_profiles(self, *, only_enabled: bool = True) -> list[dict]:
        reg = _load_registry(self.anet_root)
        if reg is None:
            return []
        try:
            return reg.list_all(only_enabled=only_enabled, include_models=True)
        except Exception:
            return []

    def _executor_for(self, harness: str, executable: str | None):
        key = (harness, str(executable or ''))
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None:
                return cached
            exec_cfg = (self.config.get('executor') or {}) if isinstance(self.config, dict) else {}
            if harness == 'codex':
                if isinstance(self.primary, CodexExecutor) and (not executable or str(self.primary.command) == str(executable)):
                    inst = self.primary
                else:
                    inst = CodexExecutor(
                        command=executable,
                        sandbox=exec_cfg.get('sandbox', 'workspace-write'),
                        codex_home=exec_cfg.get('codex_home'),
                        config=exec_cfg.get('config', ()),
                        approval_policy=exec_cfg.get('approval_policy', 'never'),
                        slim_desktop_bloat=True,
                    )
            elif harness == 'claude_code':
                inst = ClaudeCliExecutor(command=executable, permission_mode='acceptEdits')
            else:
                inst = self.primary
            if inst is not None:
                self._cache[key] = inst
            return inst

    def resolve_dispatch(self, profile_id: str | None):
        """Returns `(executor, profile_dict_or_None)`."""
        if not profile_id or not isinstance(profile_id, str):
            return self.primary, None
        reg = _load_registry(self.anet_root)
        if reg is None:
            return self.primary, None
        prof = reg.resolve(profile_id)
        if prof is None:
            return self.primary, None
        inst = self._executor_for(prof['harness'], prof.get('executable'))
        if inst is None:
            return self.primary, None
        return inst, prof
