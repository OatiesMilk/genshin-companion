from __future__ import annotations

import ast
import io
import re
import tokenize
from pathlib import Path

from app.security import find_raw_cookie_log_violations

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_APP_DIR = REPO_ROOT / "backend" / "app"
BACKEND_SCRIPTS_DIR = REPO_ROOT / "backend" / "scripts"
BACKEND_TESTS_DIR = REPO_ROOT / "backend" / "tests"
TRAY_LAUNCHER = REPO_ROOT / "backend" / "tray_launcher.py"
PACKAGING_DIR = REPO_ROOT / "packaging"

_FORBIDDEN_API_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"\b(?:ReadProcessMemory|WriteProcessMemory|OpenProcess"
            r"|NtReadVirtualMemory|NtWriteVirtualMemory)\b"
        ),
        "Memory/process attachment is forbidden under AGENTS.md §1. "
        "Keep Genshin Companion 100% passive and read-only.",
    ),
    (
        re.compile(
            r"\b(?:SendInput|keybd_event|mouse_event|pyautogui|pydirectinput)\b"
            r"|pynput\.(?:keyboard|mouse)\.Controller"
            r"|\b(?:keyboard|mouse)\.(?:send|press|release|write|click|move)\b"
        ),
        "Synthetic input or macro injection is forbidden under AGENTS.md §1. "
        "Only passive screen reading on user hotkeys is allowed.",
    ),
    (
        re.compile(
            r"\b(?:AttachThreadInput|SetWindowsHookEx|CallNextHookEx"
            r"|CreateRemoteThread|VirtualAllocEx)\b"
        ),
        "DLL/hook/thread-input injection is forbidden. "
        "For passive window focus, use the existing SetForegroundWindow/ShowWindow helpers.",
    ),
    (
        re.compile(r"taskkill\s+/F\s+/IM", re.IGNORECASE),
        "Unscoped 'taskkill /F /IM' kills sibling portable copies. "
        "Use path-scoped StopInstalledApp in packaging/installer.iss and per-PID shutdown events.",
    ),
)

_ROOT_MARKDOWN_ALLOWLIST: frozenset[str] = frozenset(
    {"README.md", "AGENTS.md", "PLAN.md", "TODO.md"}
)


def _strip_python_comments(source: str) -> str:
    """Return source with Python comments removed so explanatory comments do not trigger scans."""
    out: list[str] = []
    last_lineno = 1
    last_col = 0
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type == tokenize.COMMENT:
            continue
        start_line, start_col = tok.start
        if start_line > last_lineno:
            out.append("\n" * (start_line - last_lineno))
            last_col = 0
        if start_col > last_col:
            out.append(" " * (start_col - last_col))
        out.append(tok.string)
        last_lineno, last_col = tok.end
    return "".join(out)


def _strip_script_comments(source: str, suffix: str) -> str:
    lowered = suffix.lower()
    lines: list[str] = []
    for line in source.splitlines():
        stripped = line.lstrip()
        if lowered == ".iss" and stripped.startswith(";"):
            continue
        if lowered == ".vbs" and stripped.startswith("'"):
            continue
        if lowered == ".bat" and (
            stripped.startswith("::") or stripped.upper().startswith("REM ")
        ):
            continue
        if lowered == ".ps1" and stripped.startswith("#"):
            continue
        lines.append(line)
    return "\n".join(lines)


def _iter_runtime_files() -> list[Path]:
    files = sorted(BACKEND_APP_DIR.rglob("*.py"))
    if BACKEND_SCRIPTS_DIR.is_dir():
        files.extend(sorted(BACKEND_SCRIPTS_DIR.glob("*.py")))
    if TRAY_LAUNCHER.is_file():
        files.append(TRAY_LAUNCHER)
    if PACKAGING_DIR.is_dir():
        files.extend(sorted(PACKAGING_DIR.glob("*.cs")))
        files.extend(sorted(PACKAGING_DIR.glob("*.iss")))
        files.extend(sorted(PACKAGING_DIR.glob("*.ps1")))
    for pattern in ("launch*.ps1", "launch*.vbs", "launch*.bat"):
        files.extend(sorted(REPO_ROOT.glob(pattern)))
    return files


def test_passive_read_only_safety_guardrails() -> None:
    violations: list[str] = []
    for path in _iter_runtime_files():
        raw = path.read_text(encoding="utf-8")
        cleaned = (
            _strip_python_comments(raw)
            if path.suffix == ".py"
            else _strip_script_comments(raw, path.suffix)
        )
        rel = path.relative_to(REPO_ROOT).as_posix()
        for pattern, guidance in _FORBIDDEN_API_PATTERNS:
            for match in pattern.finditer(cleaned):
                lineno = cleaned[: match.start()].count("\n") + 1
                violations.append(f"{rel}:{lineno} matched '{match.group(0)}' -> {guidance}")
    assert not violations, "Passive/read-only guardrail violations:\n" + "\n".join(violations)


def test_no_raw_hoyolab_cookie_logging() -> None:
    violations: list[str] = []
    py_files = sorted(BACKEND_APP_DIR.rglob("*.py"))
    if TRAY_LAUNCHER.is_file():
        py_files.append(TRAY_LAUNCHER)
    for path in py_files:
        raw = path.read_text(encoding="utf-8")
        for lineno, ident in find_raw_cookie_log_violations(raw):
            rel = path.relative_to(REPO_ROOT).as_posix()
            violations.append(
                f"{rel}:{lineno} passes '{ident}' to print/logger -> "
                "Never log or print raw HoYoLAB cookie values; log only bool(...) presence."
            )
    assert not violations, "HoYoLAB cookie logging violation:\n" + "\n".join(violations)


def _list_has_hidden_powershell_flags(node: ast.AST | None) -> bool:
    if not isinstance(node, (ast.List, ast.Tuple)):
        return False
    str_vals = [
        elt.value.lower()
        for elt in node.elts
        if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
    ]
    return "-windowstyle" in str_vals and "hidden" in str_vals


def _collect_hidden_ps_vars(func_node: ast.AST) -> set[str]:
    hidden_vars: set[str] = set()
    for node in ast.walk(func_node):
        if isinstance(node, ast.Assign) and _list_has_hidden_powershell_flags(node.value):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    hidden_vars.add(target.id)
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and _list_has_hidden_powershell_flags(node.value)
        ):
            hidden_vars.add(node.target.id)
    return hidden_vars


def test_hidden_powershell_tests_use_create_no_window() -> None:
    violations: list[str] = []
    for path in sorted(BACKEND_TESTS_DIR.glob("*.py")):
        if path.name == Path(__file__).name:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module)):
                continue
            if not isinstance(node, ast.Module):
                hidden_vars = _collect_hidden_ps_vars(node)
            else:
                hidden_vars = set()
            for call in ast.walk(node):
                if not isinstance(call, ast.Call):
                    continue
                if not (
                    isinstance(call.func, ast.Attribute)
                    and isinstance(call.func.value, ast.Name)
                    and call.func.value.id == "subprocess"
                    and call.func.attr in {"run", "Popen"}
                ):
                    continue
                cmd_arg = call.args[0] if call.args else next(
                    (kw.value for kw in call.keywords if kw.arg == "args"),
                    None,
                )
                uses_hidden = _list_has_hidden_powershell_flags(cmd_arg) or (
                    isinstance(cmd_arg, ast.Name) and cmd_arg.id in hidden_vars
                )
                if not uses_hidden:
                    continue
                has_creationflags = any(kw.arg == "creationflags" for kw in call.keywords)
                if not has_creationflags:
                    rel = path.relative_to(REPO_ROOT).as_posix()
                    violations.append(
                        f"{rel}:{call.lineno} launches '-WindowStyle Hidden' without "
                        "'creationflags=CREATE_NO_WINDOW' -> Omitting CREATE_NO_WINDOW hijacks "
                        "and minimizes the developer's active PowerShell console on Windows."
                    )
    assert not violations, "\n".join(violations)


def test_root_markdown_allowlist() -> None:
    stray = sorted(
        p.name for p in REPO_ROOT.glob("*.md") if p.name not in _ROOT_MARKDOWN_ALLOWLIST
    )
    assert not stray, (
        f"Unexpected root markdown file(s): {stray}. "
        "Place one-off handoffs/notes in .agent-handoff/ or artifacts instead of repo root."
    )
