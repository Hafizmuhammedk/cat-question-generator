import math

import pytest

from qgen.validate.sandbox import find_violations, run_solution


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
    # macOS ignores RLIMIT_AS, so this relies on the parent's RSS watchdog.
    result = run_solution("big = [0] * (10 ** 10)\nanswer = 1", timeout_s=30)
    assert not result.ok
    assert "memory" in result.error.lower()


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
