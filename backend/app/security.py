from __future__ import annotations

import ast
from urllib.parse import urlsplit

from fastapi import HTTPException, Request, status

from app.config import Settings
from app.paths import is_frozen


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
    scheme = (request.url.scheme or "http").lower()
    netloc = (request.url.netloc or "").lower()
    if netloc:
        trusted.add(f"{scheme}://{netloc}")

    hostname = (request.url.hostname or "").lower()
    port = request.url.port
    port_suffix = f":{port}" if port is not None else ""
    if hostname in {"127.0.0.1", "localhost"}:
        trusted.add(f"{scheme}://127.0.0.1{port_suffix}")
        trusted.add(f"{scheme}://localhost{port_suffix}")

    if not is_frozen():
        settings: Settings = request.app.state.settings
        for entry in settings.cors_origins_list:
            normalized = normalize_origin(entry)
            if normalized:
                trusted.add(normalized)
    return trusted


def verify_local_action_request(request: Request, *, expected_action: str) -> None:
    """Reject cross-origin, cross-port, or simple-form requests on local mutations."""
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
            is_frozen() and site_val not in {"same-origin", "none"}
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cross-site updater requests are blocked.",
            )

    action_header = request.headers.get("x-genshin-companion-action", "").strip().lower()
    if action_header != expected_action.strip().lower():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Missing required {expected_action} action header.",
        )


def require_local_action(expected_action: str):
    """Build a FastAPI dependency enforcing local-origin + custom-action CSRF protection."""

    def _dependency(request: Request) -> None:
        verify_local_action_request(request, expected_action=expected_action)

    return _dependency


_SENSITIVE_COOKIE_IDENTIFIERS: frozenset[str] = frozenset(
    {"ltoken_v2", "ltmid_v2", "cookie_header", "ltoken", "ltuid_v2", "ltuid"}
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
    "build_trusted_local_origins",
    "find_raw_cookie_log_violations",
    "normalize_origin",
    "require_local_action",
    "verify_local_action_request",
]
