import math
import subprocess
import sys
import time
from pathlib import Path

import pytest

from qgen.validate.sandbox import _memory_used, find_violations, run_solution


def test_runs_plain_arithmetic():
    result = run_solution("answer = (250 - 200) / 200 * 100")
    assert result.ok
    assert result.value == pytest.approx(25)


def test_converts_fractions_and_sympy_values():
    fraction = run_solution("from fractions import Fraction\nanswer = Fraction(3, 4)")
    assert fraction.value == pytest.approx(0.75)

    roots = run_solution(
        "import sympy\nx = sympy.symbols('x')\nanswer = max(sympy.solve(x**2 - 5*x + 6, x))"
    )
    assert roots.ok, roots.error
    assert roots.value == pytest.approx(3)

    surd = run_solution("import sympy\nanswer = 2 * sympy.sqrt(3)")
    assert surd.value == pytest.approx(2 * math.sqrt(3))


def test_printing_does_not_break_the_result():
    result = run_solution("print('working...')\nanswer = 7")
    assert result.ok
    assert result.value == 7


@pytest.mark.parametrize(
    "code",
    [
        "import os\nanswer = 1",
        "from subprocess import run\nanswer = 1",
        "import importlib\nanswer = 1",
        "answer = open('/etc/passwd').read()",
        "answer = __import__('os').getpid()",
        "answer = ().__class__.__bases__[0]",
        "answer = getattr(1, 'real')",
        "answer = eval('1+1')",
        "from . import x\nanswer = 1",
    ],
)
def test_blocks_dangerous_code_before_running_it(code):
    assert find_violations(code)
    result = run_solution(code)
    assert not result.ok
    assert result.error.startswith("blocked")


def test_requires_an_answer_variable():
    assert find_violations("result = 5")
    assert not run_solution("result = 5").ok


def test_syntax_errors_are_violations():
    assert find_violations("answer = (1 +")


def test_infinite_loop_times_out():
    result = run_solution("while True:\n    pass\nanswer = 1", timeout_s=2)
    assert not result.ok
    assert "time" in result.error


def test_memory_bomb_is_stopped_by_the_memory_limit_not_the_timeout():
    # macOS ignores RLIMIT_AS, so this relies on the parent's watchdog. It used
    # to read RSS, which macOS keeps low by compressing the bomb's pages under
    # memory pressure, so under load the bomb ran until the timeout instead.
    started = time.monotonic()
    result = run_solution("big = [0] * (10 ** 10)\nanswer = 1", timeout_s=30)
    assert not result.ok
    assert "memory" in result.error.lower()
    assert time.monotonic() - started < 10


def test_memory_reading_of_a_finished_process_is_none():
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    assert _memory_used(child.pid) is None


def test_runtime_error_is_reported():
    result = run_solution("answer = 1 / 0")
    assert not result.ok
    assert "ZeroDivisionError" in result.error


@pytest.mark.parametrize(
    "code",
    [
        "answer = 'twelve'",
        "answer = [1, 2]",
        "answer = True",
        "answer = float('nan')",
        "import sympy\nanswer = sympy.sqrt(-1)",
    ],
)
def test_non_numeric_answers_are_rejected(code):
    result = run_solution(code)
    assert not result.ok


def test_environment_secrets_are_not_visible(monkeypatch):
    # Simulate an escape from the first two layers: allow `os` and skip the AST
    # check. The child must still see an empty environment.
    from qgen.validate import sandbox

    monkeypatch.setenv("GOOGLE_API_KEY", "secret-value")
    monkeypatch.setattr(sandbox, "ALLOWED_MODULES", sandbox.ALLOWED_MODULES | {"os"})

    result = sandbox._execute("import os\nanswer = len(os.environ.get('GOOGLE_API_KEY', ''))", 10)
    assert result.ok, result.error
    assert result.value == 0


# --- Escapes found in review. Each one ran arbitrary code before the fix. ---

FRAME_WALK = """def g():
    yield gen.gi_frame.f_back
gen = g()
for caller in gen:
    break
real = caller.f_back.f_globals['builtins']
answer = len(real.open('/etc/hosts').read())
"""


@pytest.mark.parametrize(
    "code",
    [
        FRAME_WALK,
        "import sympy\nanswer = sympy.sympify(\"__import__('os').getpid()\")",
        "import sympy\nanswer = sympy.external.import_module('os').getpid()",
        "import sympy\nanswer = sympy.parse_expr('1')",
        "import sympy\nf = sympy.lambdify([], 1)\nanswer = f()",
        "import sympy.parsing\nanswer = 1",
        "from sympy.external import import_module\nanswer = 1",
        "import math\nanswer = math.open",
    ],
)
def test_known_escapes_are_blocked_by_the_ast_check(code):
    assert find_violations(code)
    assert not run_solution(code).ok


def test_sympy_string_parsing_is_disabled_at_runtime():
    # S("...") passes the AST check but would route the string through eval.
    result = run_solution("import sympy\nanswer = sympy.S('2') + 1")
    assert not result.ok
    assert "disabled" in result.error


def test_sympy_without_strings_still_works():
    code = (
        "import sympy\n"
        "x = sympy.Symbol('x')\n"
        "answer = sympy.S(1) / 3 + sympy.nsimplify(sympy.solve(x**2 - 4, x)[1])"
    )
    result = run_solution(code)
    assert result.ok, result.error
    assert result.value == pytest.approx(1 / 3 + 2)


# --- OS-level isolation: simulate a full escape from the Python layers. ---

macos_only = pytest.mark.skipif(sys.platform != "darwin", reason="uses sandbox-exec")
REPO_README = Path(__file__).resolve().parents[2] / "README.md"


@pytest.fixture
def escaped(monkeypatch):
    """Run code as if the AST check and import allowlist had both been bypassed."""
    from qgen.validate import sandbox

    monkeypatch.setattr(
        sandbox, "ALLOWED_MODULES", sandbox.ALLOWED_MODULES | {"os", "socket", "subprocess"}
    )
    return lambda code: sandbox._execute(code, 10)


@macos_only
def test_os_sandbox_blocks_file_writes(escaped, tmp_path):
    target = tmp_path / "pwned.txt"
    result = escaped(
        f"import os\nfd = os.open({str(target)!r}, os.O_CREAT | os.O_WRONLY)\nanswer = 1"
    )
    assert not result.ok
    assert not target.exists()


@macos_only
def test_os_sandbox_blocks_network(escaped):
    code = (
        "import socket\n"
        "s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)\n"
        "s.settimeout(2)\n"
        "s.connect(('1.1.1.1', 80))\n"
        "answer = 1"
    )
    assert not escaped(code).ok


@macos_only
def test_os_sandbox_blocks_spawning_processes(escaped):
    assert not escaped("import subprocess\nsubprocess.run(['/usr/bin/true'])\nanswer = 1").ok


@macos_only
def test_os_sandbox_blocks_reading_the_home_directory(escaped):
    assert REPO_README.exists()
    code = f"import os\nfd = os.open({str(REPO_README)!r}, os.O_RDONLY)\nanswer = 1"
    assert not escaped(code).ok


@macos_only
def test_os_sandbox_still_allows_normal_solutions(escaped):
    result = escaped("import sympy\nanswer = sympy.sqrt(16)")
    assert result.ok, result.error
    assert result.value == 4


@macos_only
def test_os_sandbox_denies_by_default(escaped):
    # /etc/passwd is outside the home directory, so only a deny-by-default
    # profile blocks it. An allow-default profile let it through.
    assert not escaped("import os\nfd = os.open('/etc/passwd', os.O_RDONLY)\nanswer = 1").ok


@pytest.mark.parametrize(
    "code",
    [
        "import functools\nanswer = functools.reduce(lambda a, b: a, ['__class__'], 1)",
        "import sympy\nanswer = sympy.mpmath",
        "import math\nanswer = math.operator",
    ],
)
def test_dunder_strings_and_extra_modules_are_blocked(code):
    assert find_violations(code)


def test_refuses_to_run_without_an_os_sandbox(monkeypatch):
    from qgen.validate import sandbox

    monkeypatch.setattr(sandbox, "_SANDBOX_EXEC", None)
    monkeypatch.delenv("QGEN_ALLOW_UNSANDBOXED", raising=False)
    result = run_solution("answer = 1")
    assert not result.ok
    assert result.error.startswith("refused")


def test_unsandboxed_run_needs_explicit_opt_in(monkeypatch):
    from qgen.validate import sandbox

    monkeypatch.setattr(sandbox, "_SANDBOX_EXEC", None)
    monkeypatch.setenv("QGEN_ALLOW_UNSANDBOXED", "1")
    result = run_solution("answer = 1")
    assert result.ok, result.error


# --- Attribute allowlist: anything not explicitly listed is blocked. ---


@pytest.mark.parametrize(
    "code",
    [
        "import sympy\nanswer = sympy.core",
        "import sympy\nm = sympy.inspect\nanswer = 1",
        "import sympy\nanswer = sympy.getmembers",
        "import sympy\nanswer = len(sympy.Symbol('x').getattr_static)",
        "from sympy import core\nanswer = 1",
        "answer = len(b'__class__')",
        "x = 'a'\nanswer = len(f'{x}')",
    ],
)
def test_anything_outside_the_allowlist_is_blocked(code):
    assert find_violations(code)


def test_typical_quant_solutions_pass_the_allowlist():
    code = """
import math
from fractions import Fraction
from itertools import combinations
import sympy

x, y = sympy.symbols('x y')
roots = sympy.solve(sympy.Eq(x**2 - 5*x + 6, 0), x)
ways = len(list(combinations(range(5), 2)))
share = Fraction(3, 4) * 40
values = []
values.append(math.comb(5, 2))
total = sympy.nsimplify(max(roots)).evalf()
answer = float(total) + ways + float(share) + values[0] + math.sqrt(16)
"""
    assert find_violations(code) == []
    result = run_solution(code)
    assert result.ok, result.error
    assert result.value == pytest.approx(3 + 10 + 30 + 10 + 4)


# --- Syntax allowlist and indirect routes to lambdify. ---


@pytest.mark.parametrize(
    "code",
    [
        "match 5:\n    case int(real=r):\n        pass\nanswer = 1",
        "with x as y:\n    pass\nanswer = 1",
        "def g():\n    yield 1\nanswer = 1",
        "answer = (n := 5)",
        "global q\nanswer = 1",
        "import sympy\nx = sympy.Symbol('x')\nanswer = sympy.nsolve(x - 2, 1)",
    ],
)
def test_syntax_and_functions_outside_the_allowlist_are_blocked(code):
    assert find_violations(code)


def test_lambdify_is_disabled_everywhere_sympy_imported_it():
    # nsolve reaches lambdify through sympy.solvers' own import of it, which a
    # name-based patch on sympy.lambdify alone did not cover.
    from qgen.validate import sandbox

    code = "import sympy\nx = sympy.Symbol('x')\nanswer = sympy.nsolve(x - 2, 1)"
    result = sandbox._execute(code, 10)
    assert not result.ok
    assert "disabled" in result.error
