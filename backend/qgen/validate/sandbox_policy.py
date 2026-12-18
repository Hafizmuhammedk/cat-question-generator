"""What generated solution code is allowed to touch.

Attributes use an allowlist, not a denylist. Three rounds of security review kept
finding new attribute chains out of sympy (frames, sympify, external,
inspect...), and a denylist can't win that race. Code that uses an attribute
not listed here is blocked, and the question goes to human review. That's a
safe failure, and the generator prompt lists these names so it rarely happens.

Syntax is allowlisted too. Python keeps adding syntax that reads attributes
without an Attribute node (match/case keyword patterns, for example), so
any node type not listed below is rejected, including ones added later.

nsolve is left out on purpose: it builds a function with lambdify, which
exec()s generated source.
"""

import ast

ALLOWED_MODULES = frozenset(
    {"math", "fractions", "itertools", "functools", "statistics", "decimal", "sympy"}
)

_MATH = """
    sqrt isqrt pi e inf tau floor ceil trunc fabs factorial comb perm gcd lcm prod fsum
    log log2 log10 exp pow sin cos tan asin acos atan atan2 hypot radians degrees isclose
    dist copysign fmod modf
"""
_STDLIB = """
    Fraction Decimal getcontext prec ROUND_HALF_UP quantize
    combinations combinations_with_replacement permutations product accumulate chain
    reduce cache lru_cache
    mean median mode stdev pstdev variance pvariance harmonic_mean geometric_mean
"""
_SYMPY = """
    Symbol symbols Eq Ne Lt Le Gt Ge solve solveset linsolve nonlinsolve roots
    Rational Integer Float S N nsimplify simplify expand factor cancel apart together
    collect sqrt cbrt root Abs floor ceiling Min Max log exp sin cos tan asin acos atan
    pi E oo I binomial factorial ff rf Sum summation product Product Poly degree
    isprime primefactors factorint divisors divisor_count totient gcd lcm igcd ilcm
    mod_inverse primerange nextprime prime Interval Union FiniteSet Reals Integers
    diff integrate limit series Matrix Piecewise
    evalf subs rhs lhs coeff args numerator denominator as_numer_denom is_integer
    is_real is_positive is_negative is_zero is_rational free_symbols n doit
    intersect union contains inf sup
"""
_BUILTIN_METHODS = """
    append extend insert pop remove sort reverse count index copy
    items keys values get setdefault update add discard
    real imag conjugate is_integer as_integer_ratio bit_length
"""

ALLOWED_ATTRIBUTES = frozenset((_MATH + _STDLIB + _SYMPY + _BUILTIN_METHODS).split())

# Builtins are already an allowlist inside the harness; these names are also
# rejected up front so the error explains itself instead of being a NameError.
BLOCKED_NAMES = frozenset(
    """
    open exec eval compile input breakpoint globals locals vars getattr setattr
    delattr type object super memoryview help exit quit format
    """.split()
)

ALLOWED_NODES: tuple[type[ast.AST], ...] = (
    # statements
    ast.Module,
    ast.Expr,
    ast.Assign,
    ast.AugAssign,
    ast.AnnAssign,
    ast.For,
    ast.While,
    ast.If,
    ast.Break,
    ast.Continue,
    ast.Pass,
    ast.Return,
    ast.FunctionDef,
    ast.Try,
    ast.ExceptHandler,
    ast.Assert,
    ast.Import,
    ast.ImportFrom,
    ast.alias,
    # expressions
    ast.Name,
    ast.Attribute,
    ast.Call,
    ast.keyword,
    ast.Constant,
    ast.BinOp,
    ast.UnaryOp,
    ast.BoolOp,
    ast.Compare,
    ast.IfExp,
    ast.Lambda,
    ast.arguments,
    ast.arg,
    ast.List,
    ast.Tuple,
    ast.Set,
    ast.Dict,
    ast.Subscript,
    ast.Slice,
    ast.Starred,
    ast.ListComp,
    ast.SetComp,
    ast.DictComp,
    ast.GeneratorExp,
    ast.comprehension,
    # operators and load/store markers
    ast.operator,
    ast.unaryop,
    ast.boolop,
    ast.cmpop,
    ast.Load,
    ast.Store,
)
