"""Defaults for receipt-bound file workers on an already paired local node.

This enables transport, not execution or peer admission. Explicit owner settings
are preserved. Each worker still verifies node identity, task receipts and bytes.
"""
from copy import deepcopy
import hashlib
from pathlib import Path
import tempfile


def defaults(config, data_dir):
    result = deepcopy(config)
    node = Path(data_dir).expanduser().resolve()
    connection = node/'portal/connection.json'
    if not connection.is_file() or connection.is_symlink():
        return result
    work = Path(config['work_dir']).expanduser().resolve() if config.get('work_dir') else None
    base = node.parent/(node.name+'-artifacts')
    def independent(path):
        return all(not (path == root or path in root.parents or root in path.parents)
                   for root in (node, work) if root is not None)
    if not independent(base):
        key = hashlib.sha256(str(node).encode()).hexdigest()[:24]
        base = Path(tempfile.gettempdir()).resolve()/('anet-artifacts-'+key)
    if not independent(base):
        raise ValueError('artifact queue needs a concrete workspace outside node and temporary storage')
    for role, enabled in [('provider', bool(config.get('executor'))), ('requester', bool(config.get('requester')))]:
        field = role+'_artifacts'
        if enabled and field not in result:
            result[field] = {'enabled': True, 'queue_dir': str(base/role)}
            if role == 'provider':
                result[field].update(max_bytes=2*1024*1024*1024, max_jobs=8, inline_bytes=700000)
    return result
