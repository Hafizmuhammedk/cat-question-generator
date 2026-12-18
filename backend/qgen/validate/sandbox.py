"""Run LLM-written solution code to get an independent value for the answer.

The code is untrusted, so there are three layers:

1. An AST allowlist rejects imports outside a few math modules, dunder access,
   and builtins like open/eval/getattr before anything runs.
2. The code runs in a separate `python -I` process with an empty environment,
   so API keys in our env are not visible even if layer 1 is bypassed.
3. That process has a CPU rlimit, a wall-clock timeout, and a memory watchdog
   in this (parent) process that kills it past MEMORY_LIMIT_MB of RSS.

This is a prototype-grade sandbox. Pure-Python sandboxes have a long history of
escapes; in production I'd run this inside a container with no network (gVisor,
Firecracker or a locked-down job runner).
"""

import ast
import json
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import psutil

ALLOWED_MODULES = frozenset(
    {"math", "fractions", "itertools", "functools", "statistics", "decimal", "sympy"}
)
BLOCKED_NAMES = frozenset(
    {
        "open",
        "exec",
        "eval",
        "compile",
        "input",
        "breakpoint",
        "globals",
        "locals",
        "vars",
        "getattr",
        "setattr",
        "delattr",
        "type",
        "object",
        "super",
        "memoryview",
        "help",
        "exit",
        "quit",
    }
)
MAX_CODE_CHARS = 5_000
DEFAULT_TIMEOUT_S = 10.0
MEMORY_LIMIT_MB = 512
WATCH_INTERVAL_S = 0.02

_HARNESS = Path(__file__).with_name("_sandbox_harness.py")


@dataclass(frozen=True)
class SandboxResult:
    ok: bool
    value: float | None = None
    error: str | None = None


def find_violations(code: str) -> list[str]:
    if len(code) > MAX_CODE_CHARS:
        return [f"code is longer than {MAX_CODE_CHARS} characters"]
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return [f"syntax error: {exc.msg} (line {exc.lineno})"]

    violations = [v for node in ast.walk(tree) if (v := _node_violation(node))]
    if not _assigns_answer(tree):
        violations.append("code never assigns a value to `answer`")
    return violations


def run_solution(code: str, timeout_s: float = DEFAULT_TIMEOUT_S) -> SandboxResult:
    violations = find_violations(code)
    if violations:
        return SandboxResult(ok=False, error="blocked: " + "; ".join(violations))
    return _execute(code, timeout_s)


def _node_violation(node: ast.AST) -> str | None:
    if isinstance(node, ast.Import):
        bad = [a.name for a in node.names if a.name.split(".")[0] not in ALLOWED_MODULES]
        return f"import of {', '.join(bad)} is not allowed" if bad else None
    if isinstance(node, ast.ImportFrom):
        root = (node.module or "").split(".")[0]
        if node.level or root not in ALLOWED_MODULES:
            return f"import from {node.module or '.'} is not allowed"
        return None
    if isinstance(node, ast.Name) and (node.id in BLOCKED_NAMES or node.id.startswith("__")):
        return f"use of `{node.id}` is not allowed"
    if isinstance(node, ast.Attribute) and node.attr.startswith("_"):
        return f"access to `.{node.attr}` is not allowed"
    if isinstance(node, ast.ClassDef):
        return "class definitions are not allowed"
    return None


def _assigns_answer(tree: ast.Module) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign | ast.AugAssign):
            targets = [node.target]
        else:
            continue
        if any(isinstance(t, ast.Name) and t.id == "answer" for t in targets):
            return True
    return False


def _execute(code: str, timeout_s: float) -> SandboxResult:
    command = [
        sys.executable,
        "-I",
        str(_HARNESS),
        ",".join(sorted(ALLOWED_MODULES)),
        str(max(1, int(timeout_s))),
        str(MEMORY_LIMIT_MB),
    ]
    process = subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        env={},  # nothing from our environment (API keys) reaches the child
    )
    try:
        # Code is capped at 5k chars, well under the pipe buffer, so this can't block.
        process.stdin.write(code)
        process.stdin.close()
        stop_reason = _watch(process, timeout_s)
        if stop_reason:
            return SandboxResult(ok=False, error=stop_reason)
        return _parse_output(process.stdout.read(), process.returncode)
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()
        process.stdout.close()


def _watch(process: subprocess.Popen[str], timeout_s: float) -> str | None:
    """Poll the child until it exits; return a reason if it had to be stopped.

    The memory check lives here, not in the child, because macOS ignores RLIMIT_AS
    and a single huge allocation holds the GIL, so a watchdog thread inside the
    child would never get to run.
    """
    deadline = time.monotonic() + timeout_s
    limit_bytes = MEMORY_LIMIT_MB * 1024 * 1024
    watched = psutil.Process(process.pid)

    while process.poll() is None:
        if time.monotonic() > deadline:
            return f"timed out after {timeout_s:g}s"
        try:
            rss = watched.memory_info().rss
        except psutil.NoSuchProcess:
            break
        if rss > limit_bytes:
            return f"stopped: used more than {MEMORY_LIMIT_MB} MB of memory"
        time.sleep(WATCH_INTERVAL_S)
    return None


def _exit_reason(returncode: int) -> str:
    if returncode >= 0:
        return f"exit code {returncode}"
    if returncode == -signal.SIGXCPU:
        return "ran out of CPU time"
    try:
        return f"killed by {signal.Signals(-returncode).name}"
    except ValueError:
        return f"killed by signal {-returncode}"


def _parse_output(stdout: str, returncode: int) -> SandboxResult:
    lines = stdout.strip().splitlines()
    if not lines:
        return SandboxResult(ok=False, error=f"solution process died: {_exit_reason(returncode)}")

    try:
        payload = json.loads(lines[-1])
    except json.JSONDecodeError:
        return SandboxResult(ok=False, error="solution process returned unreadable output")

    if payload.get("ok"):
        return SandboxResult(ok=True, value=float(payload["value"]))
    return SandboxResult(ok=False, error=str(payload.get("error", "unknown error")))
