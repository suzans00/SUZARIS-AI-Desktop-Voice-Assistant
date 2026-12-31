"""Arithmetic without eval: only whitelisted syntax is ever computed."""

from __future__ import annotations

import ast
import math
import operator
import re

_BINARY = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow,
}
_FUNCTIONS = {
    "sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan, "log": math.log10, "ln": math.log,
    "exp": math.exp, "abs": abs, "round": round, "floor": math.floor, "ceil": math.ceil, "radians": math.radians,
    "degrees": math.degrees,
}
_CONSTANTS = {"pi": math.pi, "e": math.e}
_PHRASES = [
    (r"\bplus\b", "+"), (r"\bminus\b", "-"), (r"\b(times|multiplied by)\b|×", "*"),
    (r"\b(divided by|over)\b|÷", "/"), (r"\bto the power of\b|\^", "**"), (r"\bsquared\b", "**2"),
    (r"\bcubed\b", "**3"), (r"\bsquare root of\s+([\d.]+)", r"sqrt(\1)"),
    (r"([\d.]+)\s*(?:%|percent)\s+of\b", r"\1/100*"), (r"([\d.]+)\s*(?:%|percent)(?!\s*[\d(])", r"(\1/100)"),
    (r"(?<=\d),(?=\d{3}\b)", ""),
]


def _value(node: ast.AST) -> float:
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    if isinstance(node, ast.Name) and node.id in _CONSTANTS:
        return _CONSTANTS[node.id]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = _value(node.operand)
        return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
        left, right = _value(node.left), _value(node.right)
        if isinstance(node.op, ast.Pow) and (abs(right) > 1000 or abs(left) > 1e12):
            raise ValueError("That number is too large for me to work out.")
        return _BINARY[type(node.op)](left, right)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCTIONS \
            and not node.keywords and len(node.args) <= 2:
        return _FUNCTIONS[node.func.id](*map(_value, node.args))
    raise ValueError("I can only calculate numbers and basic functions.")


def calculate(expression: str) -> str:
    text = expression.lower().strip().rstrip("=?")
    for pattern, replacement in _PHRASES:
        text = re.sub(pattern, replacement, text)
    if len(text) > 300:
        raise ValueError("That calculation is too long.")
    try:
        result = _value(ast.parse(text.strip(), mode="eval").body)
    except ZeroDivisionError as error:
        raise ValueError("I can't divide by zero.") from error
    except (SyntaxError, TypeError, OverflowError, RecursionError) as error:
        raise ValueError("I couldn't work out that calculation.") from error
    if isinstance(result, complex):
        raise ValueError("That has no real-number answer.")
    if isinstance(result, int):
        if result.bit_length() > 200:
            return f"{float(result):.6g}" if result.bit_length() < 1000 else "a number too large to say"
        return f"{result:,}"
    if not math.isfinite(result):
        raise ValueError("That has no finite answer.")
    if abs(result) >= 1e15 or 0 < abs(result) < 1e-6:
        return f"{result:.6g}"
    return f"{round(result, 8):,.8f}".rstrip("0").rstrip(".")
