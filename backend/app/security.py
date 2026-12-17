from __future__ import annotations

import ast
from urllib.parse import urlsplit

from fastapi import HTTPException, Request, status
from fastapi.responses import JSONResponse
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app import paths
from app.config import Settings, resolve_app_port

LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})
APP_CSP_HEADER = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob: https://*.hoyoverse.com https://*.hoyolab.com; "
    "connect-src 'self' ws://127.0.0.1:* ws://localhost:* http://127.0.0.1:* http://localhost:*; "
    "font-src 'self' data:; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'"
)


def parse_host_header(raw_host: str | None) -> tuple[str | None, int | None]:
    """Parse an HTTP Host header into (lowercase_hostname, port) or (None, None) if invalid."""
    if not raw_host or not isinstance(raw_host, str):
        return None, None
    cleaned = raw_host.strip()
    if not cleaned:
        return None, None
    if any(c.isspace() or ord(c) < 0x20 or ord(c) == 0x7F for c in cleaned):
        return None, None
    if any(ch in cleaned for ch in (",", "@", "/", "\\", "?", "#")):
        return None, None
    try:
        parsed = urlsplit(f"http://{cleaned}")
        port = parsed.port
    except ValueError:
        return None, None
    if parsed.path or parsed.query or parsed.fragment:
        return None, None
    if parsed.username is not None or parsed.password is not None:
        return None, None
    if port is not None and not (1 <= port <= 65535):
        return None, None
    hostname = (parsed.hostname or "").lower()
    if not hostname:
        return None, None
    return hostname, port


def is_trusted_loopback_host(
    raw_host: str | None,
    *,
    expected_port: int | None = None,
) -> bool:
    """Return True iff raw_host names a valid loopback host (and matches expected_port if set)."""
    hostname, port = parse_host_header(raw_host)
    if hostname not in LOOPBACK_HOSTS:
        return False
    if expected_port is not None:
        return port == expected_port or (port is None and expected_port == 80)
    return True


def normalize_origin(raw: str | None) -> str | None:
    if not raw or not isinstance(raw, str):
        return None
    cleaned = raw.strip().rstrip("/")
    if not cleaned or cleaned.lower() == "null":
        return None
    parsed = urlsplit(cleaned)
    if not parsed.scheme or not parsed.netloc:
        return None
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def build_trusted_local_origins(request: Request) -> set[str]:
    trusted: set[str] = set()
    raw_host = request.headers.get("host")
    expected_port = resolve_app_port() if paths.is_frozen() else None
    if not is_trusted_loopback_host(raw_host, expected_port=expected_port):
        return trusted

    scheme = (request.url.scheme or "http").lower()
    _, port = parse_host_header(raw_host)
    port_suffix = f":{port}" if port is not None else ""
    trusted.add(f"{scheme}://127.0.0.1{port_suffix}")
    trusted.add(f"{scheme}://localhost{port_suffix}")
    trusted.add(f"{scheme}://[::1]{port_suffix}")

    if not paths.is_frozen():
        app = request.scope.get("app")
        settings: Settings | None = getattr(getattr(app, "state", None), "settings", None)
        if settings is not None:
            for entry in settings.cors_origins_list:
                normalized = normalize_origin(entry)
                if normalized:
                    trusted.add(normalized)
    return trusted


def verify_local_action_request(request: Request, *, expected_action: str) -> None:
    """Reject untrusted Host, cross-origin, cross-port, or simple-form mutations."""
    expected_port = resolve_app_port() if paths.is_frozen() else None
    if not is_trusted_loopback_host(
        request.headers.get("host"),
        expected_port=expected_port,
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Untrusted request host.",
        )

    trusted = build_trusted_local_origins(request)

    raw_origin = request.headers.get("origin")
    if raw_origin is not None:
        normalized_origin = normalize_origin(raw_origin)
        if not normalized_origin or normalized_origin not in trusted:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Untrusted request origin.",
            )
    else:
        raw_referer = request.headers.get("referer")
        if raw_referer is not None:
            normalized_referer = normalize_origin(raw_referer)
            if not normalized_referer or normalized_referer not in trusted:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Untrusted request referer.",
                )

    sec_fetch_site = request.headers.get("sec-fetch-site")
    if sec_fetch_site is not None:
        site_val = sec_fetch_site.strip().lower()
        if site_val == "cross-site" or (
            paths.is_frozen() and site_val not in {"same-origin", "none"}
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cross-site local requests are blocked.",
            )

    action_header = request.headers.get("x-genshin-companion-action", "").strip().lower()
    if action_header != expected_action.strip().lower():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Missing required {expected_action} action header.",
        )


def _extract_header(headers: list[tuple[bytes, bytes]], target_name: bytes) -> str | None:
    for key, value in headers:
        if key.lower() == target_name:
            return value.decode("latin-1")
    return None


class LocalSecurityMiddleware:
    """Enforce loopback Host validation (HTTP + WS) and local-mutation CSRF protection."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        scope_type = scope.get("type")
        if scope_type not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path", ""))

        async def _send_with_security_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                hdrs = MutableHeaders(scope=message)
                hdrs.setdefault("x-frame-options", "DENY")
                hdrs.setdefault("x-content-type-options", "nosniff")
                hdrs.setdefault("referrer-policy", "no-referrer")
                if paths.is_frozen() or path not in {"/docs", "/redoc"}:
                    hdrs.setdefault("content-security-policy", APP_CSP_HEADER)
            await send(message)

        active_send = _send_with_security_headers if scope_type == "http" else send

        headers = list(scope.get("headers") or ())
        raw_host = _extract_header(headers, b"host")
        expected_port = resolve_app_port() if paths.is_frozen() else None
        if not is_trusted_loopback_host(raw_host, expected_port=expected_port):
            if scope_type == "websocket":
                await send(
                    {
                        "type": "websocket.close",
                        "code": 1008,
                        "reason": "Untrusted request host",
                    }
                )
                return
            resp = JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content={"detail": "Untrusted request host."},
            )
            await resp(scope, receive, active_send)
            return

        if scope_type == "http":
            method = str(scope.get("method", "GET")).upper()
            if path.startswith("/api/") and method in {"POST", "PUT", "PATCH", "DELETE"}:
                expected_action = (
                    "updater"
                    if path in {"/api/app/update-download", "/api/app/update-apply"}
                    else "api"
                )
                request = Request(scope, receive=receive)
                try:
                    verify_local_action_request(request, expected_action=expected_action)
                except HTTPException as exc:
                    resp = JSONResponse(
                        status_code=exc.status_code,
                        content={"detail": exc.detail},
                    )
                    await resp(scope, receive, active_send)
                    return

        await self.app(scope, receive, active_send)


def require_local_action(expected_action: str):
    """Build a FastAPI dependency enforcing local-origin + custom-action CSRF protection."""

    def _dependency(request: Request) -> None:
        verify_local_action_request(request, expected_action=expected_action)

    return _dependency


_SENSITIVE_COOKIE_IDENTIFIERS: frozenset[str] = frozenset(
    {
        "ltoken_v2",
        "ltmid_v2",
        "cookie_header",
        "ltoken",
        "ltuid_v2",
        "ltuid",
        "HOYOLAB_LTUID",
        "HOYOLAB_LTOKEN",
        "HOYOLAB_LTUID_V2",
        "HOYOLAB_LTOKEN_V2",
        "HOYOLAB_LTMID_V2",
    }
)
_LOG_METHOD_NAMES: frozenset[str] = frozenset(
    {"debug", "info", "warning", "warn", "error", "critical", "exception", "log"}
)
_PRESENCE_CALL_NAMES: frozenset[str] = frozenset({"bool", "len"})


def _is_log_or_print_call(node: ast.Call) -> bool:
    if isinstance(node.func, ast.Name) and node.func.id == "print":
        return True
    return isinstance(node.func, ast.Attribute) and node.func.attr in _LOG_METHOD_NAMES


def _contains_unredacted_cookie_expr(expr: ast.AST) -> str | None:
    if isinstance(expr, ast.Name) and expr.id in _SENSITIVE_COOKIE_IDENTIFIERS:
        return expr.id
    if isinstance(expr, ast.Attribute) and expr.attr in _SENSITIVE_COOKIE_IDENTIFIERS:
        return expr.attr
    if isinstance(expr, ast.Call):
        if isinstance(expr.func, ast.Name) and expr.func.id in _PRESENCE_CALL_NAMES:
            return None
        for sub in [*expr.args, *(kw.value for kw in expr.keywords)]:
            found = _contains_unredacted_cookie_expr(sub)
            if found:
                return found
        return None
    if isinstance(expr, ast.JoinedStr):
        for value in expr.values:
            if isinstance(value, ast.FormattedValue):
                found = _contains_unredacted_cookie_expr(value.value)
                if found:
                    return found
        return None
    for child in ast.iter_child_nodes(expr):
        if isinstance(child, ast.Constant):
            continue
        found = _contains_unredacted_cookie_expr(child)
        if found:
            return found
    return None


def find_raw_cookie_log_violations(source: str) -> list[tuple[int, str]]:
    """Return (lineno, identifier) for print/logger calls passing unredacted cookie values."""
    tree = ast.parse(source)
    violations: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not _is_log_or_print_call(node):
            continue
        for arg in node.args:
            found = _contains_unredacted_cookie_expr(arg)
            if found:
                violations.append((node.lineno, found))
        for kw in node.keywords:
            if kw.arg in _SENSITIVE_COOKIE_IDENTIFIERS:
                violations.append((node.lineno, kw.arg))
                continue
            found = _contains_unredacted_cookie_expr(kw.value)
            if found:
                violations.append((node.lineno, found))
    return violations


__all__ = [
    "LOOPBACK_HOSTS",
    "LocalSecurityMiddleware",
    "build_trusted_local_origins",
    "find_raw_cookie_log_violations",
    "is_trusted_loopback_host",
    "normalize_origin",
    "parse_host_header",
    "require_local_action",
    "verify_local_action_request",
]
