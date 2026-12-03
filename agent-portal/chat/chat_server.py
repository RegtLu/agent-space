"""Loopback HTTP adapter for browser sessions, scoped bearer clients, OAuth 2.1, and Remote MCP."""
from __future__ import annotations

import argparse
import base64
import importlib.util
import json
from pathlib import Path
import re
import sys
from urllib.parse import parse_qs, quote, urlsplit

from chat_service import ChatError, Service
from mcp_http import MCPHttpServer
from pa_gateway import OAuthError, PersonalAgentGateway

PUBLIC_PROTOCOL_PATHS = frozenset({
    '/.well-known/oauth-protected-resource',
    '/.well-known/oauth-protected-resource/mcp',
    '/.well-known/oauth-authorization-server',
    '/.well-known/openid-configuration',
    '/oauth/register',
    '/oauth/authorize',
    '/oauth/token',
    '/oauth/revoke',
    '/mcp',
})


def is_chat_route(path: str) -> bool:
    return (
        path in PUBLIC_PROTOCOL_PATHS
        or path.startswith(('/api/chat/', '/api/v1/', '/api/access-tokens', '/api/oauth/', '/api/pa-approvals'))
    )


def _extract_basic_client(auth_header: str) -> tuple[str | None, str | None]:
    if not auth_header.startswith('Basic '):
        return None, None
    try:
        decoded = base64.b64decode(auth_header[6:].strip()).decode('utf-8')
        if ':' in decoded:
            cid, sec = decoded.split(':', 1)
            return cid, sec
    except Exception:
        pass
    return None, None


def _respond_public_json(handler, obj, code=200, extra_headers=None):
    raw = b'' if obj is None else json.dumps(obj, ensure_ascii=False).encode('utf-8')
    handler.send_response(code)
    if obj is not None:
        handler.send_header('Content-Type', 'application/json; charset=utf-8')
    handler.send_header('Content-Length', str(len(raw)))
    handler.send_header('Cache-Control', 'no-store')
    handler.send_header('X-Content-Type-Options', 'nosniff')
    handler.send_header('Access-Control-Allow-Origin', '*')
    handler.send_header('Access-Control-Expose-Headers', 'WWW-Authenticate, MCP-Protocol-Version')
    if extra_headers:
        for hk, hv in extra_headers.items():
            handler.send_header(hk, hv)
    handler.end_headers()
    if handler.command != 'HEAD' and raw:
        handler.wfile.write(raw)


def _respond_mcp_unauthorized(handler, base_url: str, message: str = '需要有效的 OAuth 或 API 访问令牌。'):
    meta_url = base_url.rstrip('/') + '/.well-known/oauth-protected-resource'
    www = f'Bearer realm="agent-space", resource_metadata="{meta_url}"'
    return _respond_public_json(
        handler,
        {'error': 'unauthorized', 'error_description': message},
        401,
        {'WWW-Authenticate': www},
    )


def _read_public_body_bytes(handler, max_len: int = 262_144) -> bytes:
    if handler.headers.get('Transfer-Encoding'):
        raise ChatError('不支持分块传输编码。', 400)
    try:
        length = int(handler.headers.get('Content-Length', '0'))
    except ValueError:
        raise ChatError('请求长度头无效。', 400)
    if not 0 <= length <= max_len:
        raise ChatError('请求内容过大。', 413)
    return handler.rfile.read(length) if length else b''


def _parse_oauth_params(handler) -> dict:
    raw = _read_public_body_bytes(handler, 65_536)
    ctype = (handler.headers.get('Content-Type') or '').split(';', 1)[0].strip().lower()
    if ctype == 'application/x-www-form-urlencoded':
        parsed_qs = parse_qs(raw.decode('utf-8', 'replace'), keep_blank_values=True)
        out = {k: v[0] if v else '' for k, v in parsed_qs.items()}
    else:
        try:
            out = json.loads(raw.decode('utf-8') or '{}')
        except (ValueError, UnicodeDecodeError):
            raise OAuthError('invalid_request', '请求体必须为表单编码或 JSON 对象。')
        if not isinstance(out, dict):
            raise OAuthError('invalid_request', '请求体必须为键值对象。')
    cid_b, sec_b = _extract_basic_client(handler.headers.get('Authorization', ''))
    if cid_b and not out.get('client_id'):
        out['client_id'] = cid_b
    if sec_b and not out.get('client_secret'):
        out['client_secret'] = sec_b
    return out


def dispatch_chat_options(handler) -> bool:
    parsed = urlsplit(handler.path)
    if parsed.path in PUBLIC_PROTOCOL_PATHS:
        handler.send_response(204)
        handler.send_header('Access-Control-Allow-Origin', '*')
        handler.send_header('Access-Control-Allow-Methods', 'GET, POST, DELETE, OPTIONS')
        handler.send_header('Access-Control-Allow-Headers', 'Authorization, Content-Type, Accept, MCP-Protocol-Version, Mcp-Session-Id')
        handler.send_header('Access-Control-Max-Age', '86400')
        handler.end_headers()
        return True
    return False


def _dispatch_public_protocol(handler, method: str, parsed, portal, service, gw, mcp) -> bool:
    path = parsed.path
    if path not in PUBLIC_PROTOCOL_PATHS:
        return False
    base = gw.base_url(handler.headers.get('Host'))
    try:
        if path in ('/.well-known/oauth-protected-resource', '/.well-known/oauth-protected-resource/mcp') and method == 'GET':
            _respond_public_json(handler, gw.protected_resource_metadata(handler.headers.get('Host')))
            return True
        if path in ('/.well-known/oauth-authorization-server', '/.well-known/openid-configuration') and method == 'GET':
            _respond_public_json(handler, gw.auth_server_metadata(handler.headers.get('Host')))
            return True
        if path == '/oauth/register' and method == 'POST':
            handler.rate('oauth-register', 40)
            raw = _read_public_body_bytes(handler, 65_536)
            try:
                payload = json.loads(raw.decode('utf-8') or '{}')
            except (ValueError, UnicodeDecodeError):
                raise OAuthError('invalid_client_metadata', '注册内容必须为 JSON。')
            _respond_public_json(handler, gw.register_client(payload), 201)
            return True
        if path == '/oauth/authorize' and method == 'GET':
            handler.rate('oauth-authorize', 120)
            q = parse_qs(parsed.query, keep_blank_values=True)
            req_id = gw.start_authorization(q)
            target = base.rstrip('/') + '/#oauth=' + quote(req_id)
            handler.send_response(302)
            handler.send_header('Location', target)
            handler.send_header('Cache-Control', 'no-store')
            handler.send_header('Content-Length', '0')
            handler.end_headers()
            return True
        if path == '/oauth/token' and method == 'POST':
            handler.rate('oauth-token', 120)
            params = _parse_oauth_params(handler)
            _respond_public_json(handler, gw.exchange_token(params), 200)
            return True
        if path == '/oauth/revoke' and method == 'POST':
            handler.rate('oauth-revoke', 60)
            params = _parse_oauth_params(handler)
            _respond_public_json(handler, gw.revoke_oauth_token(str(params.get('token') or '')), 200)
            return True
        if path == '/mcp':
            auth = handler.headers.get('Authorization', '')
            if not auth.startswith('Bearer '):
                _respond_mcp_unauthorized(handler, base)
                return True
            raw_token = auth[7:].strip()
            if method == 'DELETE':
                _respond_public_json(handler, {'ok': True}, 200)
                return True
            if method == 'GET':
                try:
                    service.authenticate(raw_token, 'agents:read')
                except ChatError as err:
                    if err.status == 401:
                        _respond_mcp_unauthorized(handler, base, err.message)
                        return True
                    _respond_public_json(handler, {'error': err.message}, err.status)
                    return True
                _respond_public_json(handler, {'error': 'Use POST /mcp for JSON-RPC requests.'}, 405, {'Allow': 'POST, DELETE, OPTIONS'})
                return True
            if method == 'POST':
                raw = _read_public_body_bytes(handler, 3_800_000)
                try:
                    code, reply = mcp.handle_http_post(raw, raw_token, base)
                except ChatError as err:
                    if err.status == 401:
                        _respond_mcp_unauthorized(handler, base, err.message)
                        return True
                    _respond_public_json(handler, {'error': err.message}, err.status)
                    return True
                _respond_public_json(handler, reply, code, {'MCP-Protocol-Version': '2025-03-26'})
                return True
            _respond_public_json(handler, {'error': 'Method not allowed'}, 405)
            return True
        _respond_public_json(handler, {'error': 'Method not allowed'}, 405)
        return True
    except OAuthError as err:
        _respond_public_json(handler, {'error': err.error, 'error_description': err.description}, err.status)
        return True
    except ChatError as err:
        _respond_public_json(handler, {'error': err.message}, err.status)
        return True
    except portal.Problem as err:
        _respond_public_json(handler, {'error': err.message}, err.status)
        return True


def dispatch_chat_request(handler, method: str, portal, service, gw, mcp):
    try:
        parsed = urlsplit(handler.path)
        path = parsed.path
        if path == '/healthz' and method == 'GET':
            return handler.respond({'ok': True, 'service': 'anet-chat'})
        if _dispatch_public_protocol(handler, method, parsed, portal, service, gw, mcp):
            return
        if parsed.query or parsed.fragment or handler.headers.get('Transfer-Encoding'):
            raise ChatError('请求地址或格式无效。')
        external = path.startswith('/api/v1/')
        node_chat = (not external and path.startswith('/api/chat/')
                     and handler.headers.get('Authorization', '').startswith('Bearer '))
        if external:
            auth = handler.headers.get('Authorization', '')
            if not auth.startswith('Bearer '):
                raise ChatError('需要 Authorization: Bearer 令牌。', 401)
            principal = service.authenticate(auth[7:], 'chat:read' if method == 'GET' else 'chat:write')
            user_id = principal['user_id']
            path = '/api/chat/' + path[len('/api/v1/'):]
        elif node_chat:
            if handler.headers.get('Origin') and handler.headers['Origin'] != portal.BASE:
                raise ChatError('不接受跨站请求。', 403)
            with portal.db() as c:
                node = handler.node(c)
            user_id, principal = node['owner_id'], None
        else:
            if handler.headers.get('Origin') and handler.headers['Origin'] != portal.BASE:
                raise ChatError('不接受跨站请求。', 403)
            with portal.db() as c:
                user = handler.user(c, method != 'GET')
            user_id, principal = user['id'], None
        handler.rate('direct-chat:' + user_id, 600 if method == 'GET' else 60)
        if method in ('POST', 'PATCH', 'DELETE'):
            try:
                length = int(handler.headers.get('Content-Length', '0'))
            except ValueError:
                raise ChatError('请求格式无效。')
            max_len = 3_800_000 if (method == 'POST' and path.endswith('/messages')) else 60_000
            if not 0 <= length <= max_len:
                raise ChatError('请求内容过大。', 413)
            try:
                data = json.loads(handler.rfile.read(length) or b'{}')
            except (ValueError, UnicodeError):
                raise ChatError('请求内容必须为 JSON 对象。')
            if not isinstance(data, dict):
                raise ChatError('请求内容必须为 JSON 对象。')
        else:
            data = {}
        status = 200
        if path == '/api/chat/agents' and method == 'GET':
            result = service.agents(user_id, principal)
        elif not external and (match := re.fullmatch(r'/api/chat/agents/([A-Za-z0-9_-]{1,64})/browse', path)) and method == 'POST':
            result = service.browse_agent_fs(user_id, match[1], data, principal)
        elif path == '/api/chat/conversations' and method == 'GET':
            result = service.conversations(user_id, principal)
        elif path == '/api/chat/conversations' and method == 'POST':
            result = service.create_conversation(user_id, data, principal)
            status = 201
        elif match := re.fullmatch(r'/api/chat/conversations/([a-f0-9]{32})(/messages|/events|/cancel)?', path):
            conv_id, sub = match[1], match[2]
            if method == 'GET' and not sub:
                result = service.conversation(user_id, conv_id, principal)
            elif method == 'PATCH' and not sub:
                result = service.rename_conversation(user_id, conv_id, data, principal)
            elif method == 'DELETE' and not sub:
                result = service.delete_conversation(user_id, conv_id, principal)
            elif method == 'GET' and sub == '/events':
                service.owned(user_id, conv_id, principal)
                handler.connection.settimeout(None)
                handler.send_response(200)
                handler.send_header('Content-Type', 'text/event-stream; charset=utf-8')
                handler.send_header('Cache-Control', 'no-cache, no-store')
                handler.send_header('X-Accel-Buffering', 'no')
                handler.send_header('Connection', 'close')
                handler.end_headers()
                handler.close_connection = True
                for event_name, payload in service.stream_events(user_id, conv_id, principal):
                    chunk = ('event: ' + event_name + '\ndata: ' + payload + '\n\n').encode('utf-8')
                    handler.wfile.write(chunk)
                    handler.wfile.flush()
                return
            elif method == 'POST' and sub == '/messages':
                result = service.send(user_id, conv_id, data, principal)
                status = 202
            elif method == 'POST' and sub == '/cancel':
                result = service.cancel(user_id, conv_id, principal)
                status = 202
            else:
                raise ChatError('请求方法无效。', 405)
        elif (match := re.fullmatch(r'/api/chat/conversations/([a-f0-9]{32})/files/([a-f0-9]{32})/([0-9]{1,2})', path)) and method == 'GET':
            fp, mtype, fname, inline_ok = service.attachment_file(
                user_id, match[1], match[2], int(match[3]), principal
            )
            raw_bytes = fp.read_bytes()
            disp = 'inline' if inline_ok else f"attachment; filename*=UTF-8''{quote(fname)}"
            handler.send_response(200)
            handler.send_header('Content-Type', mtype)
            handler.send_header('Content-Length', str(len(raw_bytes)))
            handler.send_header('Content-Disposition', disp)
            handler.send_header('Cache-Control', 'private, max-age=3600')
            handler.send_header('X-Content-Type-Options', 'nosniff')
            handler.end_headers()
            handler.wfile.write(raw_bytes)
            return
        elif (match := re.fullmatch(r'/api/chat/conversations/([a-f0-9]{32})/queue/([a-f0-9]{32})', path)) and method == 'DELETE':
            result = service.cancel_queued(user_id, match[1], match[2], principal)
        elif not external and path == '/api/access-tokens' and method == 'GET':
            result = service.tokens(user_id)
        elif not external and path == '/api/access-tokens' and method == 'POST':
            result = service.create_token(user_id, data)
            status = 201
        elif not external and (match := re.fullmatch(r'/api/access-tokens/([a-f0-9]{32})', path)) and method == 'PATCH':
            result = service.update_token(user_id, match[1], data)
        elif not external and (match := re.fullmatch(r'/api/access-tokens/([a-f0-9]{32})', path)) and method == 'DELETE':
            result = service.revoke_token(user_id, match[1])
        elif not external and (match := re.fullmatch(r'/api/oauth/requests/(oareq_[A-Za-z0-9_-]{20,40})(/decision)?', path)):
            if method == 'GET' and not match[2]:
                result = gw.get_authorization_request(user_id, match[1])
            elif method == 'POST' and match[2] == '/decision':
                result = gw.decide_authorization(user_id, match[1], data)
            else:
                raise ChatError('请求方法无效。', 405)
        elif not external and path == '/api/pa-approvals' and method == 'GET':
            result = gw.list_approvals(user_id)
        elif not external and (match := re.fullmatch(r'/api/pa-approvals/(pa_[a-f0-9]{24})(/decision)?', path)):
            if method == 'GET' and not match[2]:
                result = gw.get_approval(user_id, match[1])
            elif method == 'POST' and match[2] == '/decision':
                result = gw.decide_approval(user_id, match[1], bool(data.get('approve')))
            else:
                raise ChatError('请求方法无效。', 405)
        else:
            raise ChatError('接口不存在。', 404)
        return handler.respond(result, status)
    except (ChatError, portal.Problem) as error:
        return handler.respond({'error': error.message}, error.status)
    except (BrokenPipeError, ConnectionResetError):
        pass
    except Exception:
        return handler.respond({'error': '操作暂未完成，请查询原请求状态。'}, 500)


def make_handler(portal, service, gateway=None):
    gw = gateway or PersonalAgentGateway(portal, service)
    mcp = MCPHttpServer(service, gw)

    class Handler(portal.Handler):
        server_version = 'ANetChat/1'

        def setup(self):
            super().setup()
            self.connection.settimeout(30)

        def do_OPTIONS(self):
            if dispatch_chat_options(self):
                return
            self.respond({'error': '请求方法无效。'}, 405)

        def dispatch(self, method):
            return dispatch_chat_request(self, method, portal, service, gw, mcp)

    Handler.gateway = gw
    Handler.mcp_server = mcp
    return Handler


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--portal-code', required=True)
    parser.add_argument('--port', type=int, default=8892)
    args = parser.parse_args()
    code = Path(args.portal_code).resolve()
    sys.path.insert(0, str(code))
    spec = importlib.util.spec_from_file_location('live_portal', code / 'server.py')
    portal = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(portal)
    from native_transport import PortalNode
    service = Service(portal, PortalNode)
    gateway = PersonalAgentGateway(portal, service)
    portal.ThreadingHTTPServer(('127.0.0.1', args.port), make_handler(portal, service, gateway)).serve_forever()


if __name__ == '__main__':
    main()
