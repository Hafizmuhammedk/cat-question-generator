"""Run LLM-written solution code to get an independent value for the answer.

The code is untrusted. A prompt injection in the reference corpus could make the
generator emit hostile code, so it goes through four layers:

1. An AST check: imports only from a short list of math modules (exact names,
   no submodules); attribute access only to names on an explicit allowlist
   (sandbox_policy.py); no dunder names or strings, f-strings or bytes.
2. A harness process (`python -I`) with an empty environment, restricted
   builtins, and sympy's string parser and lambdify switched off.
3. On macOS, the OS sandbox (`sandbox-exec`) with a deny-by-default profile:
   no network, no file writes, no new processes, no system service lookups,
   and no reading files under the home directory except the venv.
4. A CPU rlimit, a wall-clock timeout, and a memory watchdog in this process.

Layers 1 and 2 are speed bumps; in-process Python sandboxes are known to be
escapable, and code review found three escapes in my first version. Layer 3
is the real boundary, so without it the code does not run (fail closed). On
Linux, run the pipeline in a container with no network and set
QGEN_ALLOW_UNSANDBOXED=1 there.
"""

import ast
import ctypes
import ctypes.util
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import psutil

from qgen.validate.sandbox_policy import (
    ALLOWED_ATTRIBUTES,
    ALLOWED_MODULES,
    ALLOWED_NODES,
    BLOCKED_NAMES,
)

MAX_CODE_CHARS = 5_000
DEFAULT_TIMEOUT_S = 10.0
MEMORY_LIMIT_MB = 512
WATCH_INTERVAL_S = 0.02

_HARNESS = Path(__file__).with_name("_sandbox_harness.py")
_SANDBOX_EXEC = shutil.which("sandbox-exec") if sys.platform == "darwin" else None
# Without an OS sandbox we refuse to run solutions (fail closed) unless this is
# set, which should only happen inside a container that already isolates us.
ALLOW_UNSANDBOXED_ENV = "QGEN_ALLOW_UNSANDBOXED"


@dataclass(frozen=True)
class SandboxResult:
    ok: bool
    value: float | None = None
    error: str | None = None


def sandbox_backend() -> str | None:
    """Which OS-level isolation solution code will run under, or None if it will be refused."""
    if _SANDBOX_EXEC is not None:
        return "macOS sandbox-exec"
    if os.environ.get(ALLOW_UNSANDBOXED_ENV) == "1":
        return f"none ({ALLOW_UNSANDBOXED_ENV}=1, container assumed)"
    return None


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
    if not isinstance(node, ALLOWED_NODES):
        return f"syntax `{type(node).__name__}` is not allowed"
    if isinstance(node, ast.Import):
        bad = [alias.name for alias in node.names if alias.name not in ALLOWED_MODULES]
        return f"import of {', '.join(bad)} is not allowed" if bad else None
    if isinstance(node, ast.ImportFrom):
        if node.level or node.module not in ALLOWED_MODULES:
            return f"import from {node.module or '.'} is not allowed"
        bad = [alias.name for alias in node.names if alias.name not in ALLOWED_ATTRIBUTES]
        return f"import of {', '.join(bad)} is not allowed" if bad else None
    if isinstance(node, ast.Name) and _blocked_name(node.id):
        return f"use of `{node.id}` is not allowed"
    if isinstance(node, ast.Attribute) and node.attr not in ALLOWED_ATTRIBUTES:
        return f"access to `.{node.attr}` is not allowed"
    if isinstance(node, ast.Constant) and isinstance(node.value, bytes):
        return "bytes literals are not allowed"
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        # Strings like "__class__" only matter when something looks them up by
        # name (attrgetter, getattr, format); no quant solution needs them.
        if node.value.startswith("_") or "__" in node.value:
            return f"string {node.value[:30]!r} is not allowed"
    return None


def _blocked_name(name: str) -> bool:
    # Plain names are the solution's own variables plus the harness's builtins,
    # which are already an allowlist; this only rejects the obvious ones early.
    return name.startswith("_") or name in BLOCKED_NAMES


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


def _command(timeout_s: float) -> list[str]:
    python = [
        sys.executable,
        "-I",
        str(_HARNESS),
        ",".join(sorted(ALLOWED_MODULES)),
        str(max(1, int(timeout_s))),
        str(MEMORY_LIMIT_MB),
    ]
    if _SANDBOX_EXEC is None:
        return python
    return [_SANDBOX_EXEC, "-p", _seatbelt_profile(), *python]


def _seatbelt_profile() -> str:
    """macOS sandbox profile: deny everything, then allow what Python needs to run.

    I found the allow-list by running the harness under (deny default) and reading
    the sandbox denials from the system log. Still denied on purpose: network,
    any file write, new processes, mach service lookups (which would let it
    talk to system daemons or send Apple Events), and reading /etc/passwd or
    anything in the home directory except the venv.
    """
    base = Path(sys.base_prefix).resolve()
    readable = [
        Path(sys.prefix).resolve(),  # the venv: site-packages, pyvenv.cfg
        base,  # the Python install itself
        *_homebrew_dirs(base),  # shared libraries such as libmpdec for `decimal`
        Path("/usr/lib"),
        Path("/System"),
        Path("/usr/share/locale"),
        Path("/private/var/db/timezone"),
    ]
    allow_reads = " ".join(f'(subpath "{path}")' for path in readable)
    return f"""
(version 1)
(deny default)
(allow process-exec (literal "{sys.executable}") (subpath "{base}"))
(allow file-read-metadata)
(allow file-read-xattr (subpath "{base}"))
(allow file-read* {allow_reads} (literal "{_HARNESS.resolve()}") (literal "/dev/null")
    (literal "/dev/urandom"))
(allow file-read-data (literal "/"))
(allow file-write-data (literal "/dev/null"))
(allow sysctl-read)
"""


def _homebrew_dirs(base: Path) -> list[Path]:
    """Homebrew links Python's extension modules against libs under its prefix.

    The venv's python is a stub that re-execs Python.app inside `base`, and
    extensions like _decimal load libmpdec from /opt/homebrew/opt -> Cellar.
    """
    if "Cellar" not in base.parts:
        return []
    prefix = Path(*base.parts[: base.parts.index("Cellar")])
    return [prefix / "Cellar", prefix / "opt"]


def _execute(code: str, timeout_s: float) -> SandboxResult:
    if _SANDBOX_EXEC is None and os.environ.get(ALLOW_UNSANDBOXED_ENV) != "1":
        return SandboxResult(
            ok=False,
            error=(
                "refused: no OS sandbox on this platform. Set "
                f"{ALLOW_UNSANDBOXED_ENV}=1 only inside a container with no network."
            ),
        )
    process = subprocess.Popen(
        _command(timeout_s),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        env={},  # nothing from our environment (API keys) reaches the child
        cwd="/",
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

    while process.poll() is None:
        if time.monotonic() > deadline:
            return f"timed out after {timeout_s:g}s"
        used = _memory_used(process.pid)
        if used is None:
            break
        if used > limit_bytes:
            return f"stopped: used more than {MEMORY_LIMIT_MB} MB of memory"
        time.sleep(WATCH_INTERVAL_S)
    return None


class _RUsageInfoV0(ctypes.Structure):
    """struct rusage_info_v0 from <libproc.h>."""

    _fields_ = [("ri_uuid", ctypes.c_uint8 * 16)] + [
        (name, ctypes.c_uint64)
        for name in (
            "ri_user_time",
            "ri_system_time",
            "ri_pkg_idle_wkups",
            "ri_interrupt_wkups",
            "ri_pageins",
            "ri_wired_size",
            "ri_resident_size",
            "ri_phys_footprint",
            "ri_proc_start_abstime",
            "ri_proc_exit_abstime",
        )
    ]


_LIBPROC = ctypes.CDLL(ctypes.util.find_library("proc")) if sys.platform == "darwin" else None


def _memory_used(pid: int) -> int | None:
    """Bytes the child is using, or None once it has gone.

    On macOS this is the physical footprint, the number Activity Monitor shows.
    RSS is not enough there: under memory pressure macOS compresses and swaps
    the child's pages, so RSS of a `[0] * 10**10` bomb peaks near 800 MB and then
    falls while the process keeps writing gigabytes. The footprint counts
    compressed memory and keeps climbing. Linux has a working RLIMIT_AS in the
    harness, so RSS is a fine second line there.
    """
    if _LIBPROC is not None:
        info = _RUsageInfoV0()
        if _LIBPROC.proc_pid_rusage(pid, 0, ctypes.byref(info)) != 0:  # 0 = RUSAGE_INFO_V0
            return None
        return info.ri_phys_footprint
    try:
        return psutil.Process(pid).memory_info().rss
    except psutil.NoSuchProcess:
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
