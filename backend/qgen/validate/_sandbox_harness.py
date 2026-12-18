"""Child-process side of the sandbox. Not imported, only run by sandbox.py.

Usage: python -I _sandbox_harness.py <allowed,modules> <cpu_seconds> <memory_mb>
Reads solution code on stdin and prints one JSON line:
    {"ok": true, "value": 12.0}   or   {"ok": false, "error": "..."}

It only imports the standard library and sympy, and pre-imports the allowed modules
before lowering the resource limits, so the limits apply to the solution code and
not to sympy's own import.
"""

import builtins
import contextlib
import decimal
import fractions
import functools  # noqa: F401  (pre-imported so the solution can use it)
import io
import itertools  # noqa: F401
import json
import math
import resource
import statistics  # noqa: F401
import sys

import sympy

SAFE_BUILTIN_NAMES = (
    "abs all any bool dict divmod enumerate filter float frozenset int isinstance "
    "len list map max min pow print range reversed round set sorted str sum tuple zip "
    "ArithmeticError Exception ValueError ZeroDivisionError"
).split()


def main() -> None:
    allowed = frozenset(sys.argv[1].split(","))
    cpu_seconds = int(sys.argv[2])
    memory_bytes = int(sys.argv[3]) * 1024 * 1024
    code = sys.stdin.read()

    _disable_sympy_string_eval()
    _limit_resources(cpu_seconds, memory_bytes)
    namespace = {"__builtins__": _safe_builtins(allowed), "__name__": "__solution__"}

    try:
        with contextlib.redirect_stdout(io.StringIO()):
            exec(compile(code, "<solution>", "exec"), namespace)  # noqa: S102 - this is the sandbox
        value = _to_float(namespace.get("answer"))
    except BaseException as exc:  # noqa: BLE001 - report every failure, including MemoryError
        _emit({"ok": False, "error": f"{type(exc).__name__}: {exc}"[:500]})
        return
    _emit({"ok": True, "value": value})


def _disable_sympy_string_eval() -> None:
    """Make sympy refuse to parse strings or compile functions.

    Many sympy functions accept a string and pass it to sympify, which ends in
    eval() with real builtins (sympy.S("..."), sympy.solve("...")), and several
    reach lambdify, which exec()s generated source. Sympy modules import these by
    name (`from ... import lambdify`), so each holds its own reference: ten of
    them for lambdify. Replacing the function on every loaded sympy module that
    holds the original catches all of them; anything imported later picks up
    the replacement from the patched source module.
    """
    import sympy.parsing.sympy_parser  # noqa: F401  (make sure it's loaded)
    import sympy.utilities.lambdify  # noqa: F401

    parser = sys.modules["sympy.parsing.sympy_parser"]
    originals = {
        "parse_expr": parser.parse_expr,
        "eval_expr": parser.eval_expr,
        "lambdify": sys.modules["sympy.utilities.lambdify"].lambdify,
    }

    def refuse(*_args, **_kwargs):
        raise RuntimeError("sympy string parsing and lambdify are disabled in the sandbox")

    for name, module in list(sys.modules.items()):
        if module is None or not (name == "sympy" or name.startswith("sympy.")):
            continue
        for attr, original in originals.items():
            if getattr(module, attr, None) is original:
                setattr(module, attr, refuse)


def _limit_resources(cpu_seconds: int, memory_bytes: int) -> None:
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 1))
    # macOS doesn't honour RLIMIT_AS; RLIMIT_DATA is the closest it supports.
    for limit in (resource.RLIMIT_AS, resource.RLIMIT_DATA):
        with contextlib.suppress(ValueError, OSError):
            resource.setrlimit(limit, (memory_bytes, memory_bytes))


def _safe_builtins(allowed: frozenset[str]) -> dict:
    real_import = builtins.__import__

    def limited_import(name, globals=None, locals=None, fromlist=(), level=0):
        if level != 0 or name.split(".")[0] not in allowed:
            raise ImportError(f"import of {name} is not allowed")
        return real_import(name, globals, locals, fromlist, level)

    safe = {name: getattr(builtins, name) for name in SAFE_BUILTIN_NAMES}
    safe["__import__"] = limited_import
    return safe


def _to_float(value: object) -> float:
    if isinstance(value, bool) or value is None:
        raise TypeError(f"`answer` must be a number, got {type(value).__name__}")
    if isinstance(value, int | float | fractions.Fraction | decimal.Decimal):
        result = float(value)
    elif isinstance(value, sympy.Basic):
        evaluated = sympy.N(value)
        if not evaluated.is_real:
            raise TypeError(f"`answer` is not a real number: {value}")
        result = float(evaluated)
    else:
        raise TypeError(f"`answer` must be a number, got {type(value).__name__}")

    if not math.isfinite(result):
        raise ValueError(f"`answer` is not finite: {result}")
    return result


def _emit(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload) + "\n")


if __name__ == "__main__":
    main()
