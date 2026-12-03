"""Portal graph & direct agent chat client bridge using node bearer credentials."""
import base64
import json
import mimetypes
from pathlib import Path
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

from . import origin
from .network import NetworkError, NoRedirect, PORTAL, RemoteFailure, plain, read_private

SCHEMA = 'anet-portal-chat/1'
CHAT_LIMIT = 4_194_304
AGENT_ID = re.compile(r'^[a-f0-9]{24}$')
CONV_ID = re.compile(r'^[a-f0-9]{32}$')
SAFE_KEY = re.compile(r'^[A-Za-z0-9._-]{1,120}$')
ALLOWED_PATHS = re.compile(
    r'^(/api/node/graph|/api/chat/agents|/api/chat/conversations'
    r'(?:/[a-f0-9]{32}(?:/messages|/cancel|/queue/[a-f0-9]{32}|/files/[a-f0-9]{32}/[0-9]{1,2})?)?)$'
)

MESSAGES = {
    'not_logged_in': '请先在「账户与连接」登录并连接门户账户。',
    'portal_invalid': '门户地址格式无效。',
    'existing_portal_preserved': '账户与连接记录所属门户不一致，请检查账户连接。',
    'portal_operation_refused': '不支持的门户对话操作。',
    'portal_unavailable': '暂时无法连接门户，请检查网络或服务状态后重试。',
    'portal_response_invalid': '门户返回格式无效，请稍后刷新。',
    'portal_auth_failed': '设备登录凭证已失效或权限不足，请在「账户与连接」重新登录。',
    'request_invalid': '请求参数无效。',
}


def _call_portal(portal, token, method, path, body=None, timeout=30, opener_factory=None):
    if method not in ('GET', 'POST', 'DELETE') or not ALLOWED_PATHS.fullmatch(path):
        raise NetworkError('portal_operation_refused')
    headers = {
        'Accept': 'application/json',
        'Authorization': 'Bearer ' + token,
    }
    data = None
    if body is not None:
        headers['Content-Type'] = 'application/json'
        data = json.dumps(body, ensure_ascii=False).encode('utf-8')
    req = Request(portal + path, data=data, headers=headers, method=method)
    opener = opener_factory() if opener_factory else build_opener(NoRedirect)
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read(CHAT_LIMIT + 1)
    except HTTPError as err:
        raw_err = b''
        try:
            raw_err = err.read(16384)
        except Exception:
            pass
        status = err.code
        err.close()
        detail = ''
        if raw_err:
            try:
                parsed = json.loads(raw_err.decode('utf-8', errors='replace'))
                if isinstance(parsed, dict) and isinstance(parsed.get('error'), str):
                    detail = parsed['error']
            except Exception:
                pass
        if status in (401, 403):
            raise NetworkError('portal_auth_failed') from None
        raise RemoteFailure(status) if not detail else RuntimeError(detail)
    except (OSError, URLError, TimeoutError):
        raise NetworkError('portal_unavailable') from None
    if len(raw) > CHAT_LIMIT:
        raise NetworkError('portal_response_invalid')
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError):
        raise NetworkError('portal_response_invalid') from None
    if not isinstance(value, dict):
        raise NetworkError('portal_response_invalid')
    return value


def execute(request, context, *, opener_factory=None):
    """Execute a bounded portal graph or direct chat action."""
    try:
        if not isinstance(request, dict) or not isinstance(context, dict):
            raise NetworkError('request_invalid')
        root = plain(context['anet_root'])
        folder = root / 'portal'
        account = read_private(folder / 'account.json')
        saved = read_private(folder / 'connection.json')
        if (not account or not account.get('username')
                or not saved or not isinstance(saved.get('node_token'), str) or not saved['node_token']):
            return {
                'schema': SCHEMA,
                'state': 'not_logged_in',
                'ok': True,
                'message': MESSAGES['not_logged_in'],
            }
        acc_portal = origin(account['portal']) if account.get('portal') else None
        sav_portal = origin(saved['portal']) if saved.get('portal') else None
        if acc_portal and sav_portal and acc_portal != sav_portal:
            raise NetworkError('existing_portal_preserved')
        portal = sav_portal or acc_portal or origin(PORTAL)
        token = saved['node_token']
        action = str(request.get('action', ''))
        call = lambda m, p, b=None, t=30: _call_portal(portal, token, m, p, b, t, opener_factory)

        if action == 'graph':
            graph = call('POST', '/api/node/graph', {})
            return {
                'schema': SCHEMA,
                'state': 'ready',
                'ok': True,
                'portal': portal,
                'username': str(account.get('username', '')),
                'graph': graph,
            }

        if action == 'conversations':
            agents = call('GET', '/api/chat/agents')
            convs = call('GET', '/api/chat/conversations')
            return {
                'schema': SCHEMA,
                'state': 'ready',
                'ok': True,
                'agents': agents.get('agents', []),
                'conversations': convs.get('conversations', []),
            }

        if action == 'open_agent_chat':
            aid = str(request.get('agent_id', ''))
            if not AGENT_ID.fullmatch(aid):
                raise NetworkError('request_invalid')
            convs = call('GET', '/api/chat/conversations').get('conversations', [])
            matching = [c for c in convs if isinstance(c, dict) and c.get('agent_id') == aid]
            req_cid = request.get('conversation_id')
            target_cid = None
            if request.get('new_thread') is not True:
                if isinstance(req_cid, str) and CONV_ID.fullmatch(req_cid):
                    if any(c.get('id') == req_cid for c in matching):
                        target_cid = req_cid
                if target_cid is None and matching:
                    healthy = [c for c in matching if c.get('state') not in ('canceled', 'cancelled', 'failed')]
                    if healthy:
                        target_cid = healthy[0].get('id')
                    elif matching[0].get('state') not in ('canceled', 'cancelled'):
                        target_cid = matching[0].get('id')
            if target_cid is None:
                created = call('POST', '/api/chat/conversations', {'agent_id': aid})
                target_cid = created.get('id')
                if not isinstance(target_cid, str) or not CONV_ID.fullmatch(target_cid):
                    raise NetworkError('portal_response_invalid')
                matching = [created] + matching
            thread = call('GET', '/api/chat/conversations/' + target_cid)
            return {
                'schema': SCHEMA,
                'state': 'ready',
                'ok': True,
                'thread': thread,
                'conversations': matching,
            }

        if action == 'conversation':
            cid = str(request.get('conversation_id', ''))
            if not CONV_ID.fullmatch(cid):
                raise NetworkError('request_invalid')
            thread = call('GET', '/api/chat/conversations/' + cid)
            return {'schema': SCHEMA, 'state': 'ready', 'ok': True, 'thread': thread}

        if action == 'send':
            cid = str(request.get('conversation_id', ''))
            text = request.get('text')
            key = str(request.get('idempotency_key', ''))
            file_paths = request.get('file_paths') if isinstance(request.get('file_paths'), list) else []
            attachments = []
            total_bytes = 0
            for fp_str in file_paths[:4]:
                if not isinstance(fp_str, str) or not fp_str.strip():
                    continue
                fp = plain(Path(fp_str).expanduser())
                if not fp.is_file():
                    raise RuntimeError(f'附件文件不存在：{fp.name}')
                raw_b = fp.read_bytes()
                total_bytes += len(raw_b)
                if total_bytes > 2_200_000:
                    raise RuntimeError('单次发送附件总大小请控制在 2 MB 以内。')
                mtype = mimetypes.guess_type(fp.name)[0] or 'application/octet-stream'
                attachments.append({
                    'name': fp.name[:80],
                    'media_type': mtype,
                    'data_base64': base64.b64encode(raw_b).decode('ascii'),
                })
            if not CONV_ID.fullmatch(cid) or not SAFE_KEY.fullmatch(key):
                raise NetworkError('request_invalid')
            clean_text = text.strip() if isinstance(text, str) else ''
            if (not clean_text and not attachments) or len(clean_text) > 12000:
                raise NetworkError('request_invalid')
            payload = {'text': clean_text, 'idempotency_key': key}
            if attachments:
                payload['attachments'] = attachments
            if request.get('queue') is True:
                payload['queue'] = True
            req_model = request.get('model')
            if isinstance(req_model, str) and req_model:
                if not re.fullmatch(r'[A-Za-z0-9._:-]{1,64}', req_model):
                    raise NetworkError('request_invalid')
                payload['model'] = req_model
            req_eff = request.get('reasoning_effort')
            if isinstance(req_eff, str) and req_eff:
                if req_eff not in ('auto', 'low', 'medium', 'high', 'xhigh', 'max'):
                    raise NetworkError('request_invalid')
                payload['reasoning_effort'] = req_eff
            req_prof = request.get('profile')
            if isinstance(req_prof, str) and req_prof:
                if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{1,39}', req_prof):
                    raise NetworkError('request_invalid')
                payload['profile'] = req_prof
            req_ws = request.get('workspace')
            if isinstance(req_ws, str) and req_ws:
                if not re.fullmatch(r'[A-Za-z0-9._:-]{1,48}', req_ws):
                    raise NetworkError('request_invalid')
                payload['workspace'] = req_ws
            res = call('POST', f'/api/chat/conversations/{cid}/messages', payload, 60 if attachments else 30)
            thread = call('GET', '/api/chat/conversations/' + cid)
            return {'schema': SCHEMA, 'state': 'ready', 'ok': True, 'result': res, 'thread': thread}

        if action == 'cancel':
            cid = str(request.get('conversation_id', ''))
            if not CONV_ID.fullmatch(cid):
                raise NetworkError('request_invalid')
            res = call('POST', f'/api/chat/conversations/{cid}/cancel', {})
            thread = call('GET', '/api/chat/conversations/' + cid)
            return {'schema': SCHEMA, 'state': 'ready', 'ok': True, 'result': res, 'thread': thread}

        if action == 'cancel_queued':
            cid = str(request.get('conversation_id', ''))
            mid = str(request.get('message_id', ''))
            if not CONV_ID.fullmatch(cid) or not CONV_ID.fullmatch(mid):
                raise NetworkError('request_invalid')
            res = call('DELETE', f'/api/chat/conversations/{cid}/queue/{mid}')
            thread = call('GET', '/api/chat/conversations/' + cid)
            return {'schema': SCHEMA, 'state': 'ready', 'ok': True, 'result': res, 'thread': thread}

        if action == 'download_attachment':
            cid = str(request.get('conversation_id', ''))
            mid = str(request.get('message_id', ''))
            idx = int(request.get('idx', 0))
            name = re.sub(r'[^A-Za-z0-9._\u4e00-\u9fff-]+', '_', str(request.get('name') or f'file_{idx}')).strip('._') or f'file_{idx}'
            if not CONV_ID.fullmatch(cid) or not CONV_ID.fullmatch(mid) or not 0 <= idx <= 10:
                raise NetworkError('request_invalid')
            path = f'/api/chat/conversations/{cid}/files/{mid}/{idx}'
            if not ALLOWED_PATHS.fullmatch(path):
                raise NetworkError('portal_operation_refused')
            req = Request(portal + path, headers={'Authorization': 'Bearer ' + token}, method='GET')
            opener = opener_factory() if opener_factory else build_opener(NoRedirect)
            with opener.open(req, timeout=45) as resp:
                raw_b = resp.read(CHAT_LIMIT + 1)
            if len(raw_b) > CHAT_LIMIT:
                raise NetworkError('portal_response_invalid')
            dl_dir = root / 'client' / 'downloads' / cid[:12]
            dl_dir.mkdir(parents=True, exist_ok=True)
            dest = dl_dir / f'{mid[:8]}_{idx}_{name[:60]}'
            dest.write_bytes(raw_b)
            return {'schema': SCHEMA, 'state': 'ready', 'ok': True, 'saved_path': str(dest)}

        raise NetworkError('portal_operation_refused')
    except NetworkError as err:
        code = err.code
        return {
            'schema': SCHEMA,
            'state': 'error',
            'ok': False,
            'code': code,
            'message': MESSAGES.get(code, '连接图或对话操作未完成，请稍后重试。'),
        }
    except RemoteFailure:
        return {
            'schema': SCHEMA,
            'state': 'error',
            'ok': False,
            'code': 'portal_request_unverified',
            'message': '门户返回异常状态，请刷新后核对当前对话。',
        }
    except RuntimeError as err:
        return {
            'schema': SCHEMA,
            'state': 'error',
            'ok': False,
            'code': 'portal_error',
            'message': str(err)[:300] or '操作未能完成。',
        }
    except Exception:
        return {
            'schema': SCHEMA,
            'state': 'error',
            'ok': False,
            'code': 'portal_error',
            'message': '操作未能完成，请稍后重试。',
        }
