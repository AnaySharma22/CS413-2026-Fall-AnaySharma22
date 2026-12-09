"""Trace one LAMBDA3 program through scan, parse, type check, evaluate, and compile.

Usage (from assigns/10/MySolution):
  .venv\\Scripts\\python tools\\lambda3_trace.py
  .venv\\Scripts\\python tools\\lambda3_trace.py "1 + true"

Runs the provided Assign07 LAMBDA3 (unmodified) in this process. The
type-checker and evaluator steps are observed by wrapping the module's own
functions; nothing in lambda3.py is changed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LAMBDA3_DIR = ROOT.parents[1] / "07" / "LAMBDA3"
ASSIGN07 = ROOT.parents[1] / "07" / "MySolution"
for path in (LAMBDA3_DIR, ASSIGN07, ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import lambda3 as L  # noqa: E402

DEFAULT = "let double = lam (x: sint) => x * 2 in double(21) end"


def show_ast(node, indent=0) -> list[str]:
    pad = "  " * indent
    if isinstance(node, L.D0Eint):
        return [f"{pad}D0Eint({node.arg1})"]
    if isinstance(node, L.D0Ebtf):
        return [f"{pad}D0Ebtf({node.arg1})"]
    if isinstance(node, L.D0Evar):
        return [f"{pad}D0Evar({node.arg1!r})"]
    if isinstance(node, L.D0Eop2):
        return [f"{pad}D0Eop2({node.name!r})", *show_ast(node.arg1, indent + 1),
                *show_ast(node.arg2, indent + 1)]
    if isinstance(node, L.D0Elam):
        ann = L.format_type(node.ann) if node.ann else "?"
        return [f"{pad}D0Elam({node.arg1!r}: {ann})", *show_ast(node.arg2, indent + 1)]
    if isinstance(node, L.D0Efix):
        ann = L.format_type(node.ann) if node.ann else "?"
        return [f"{pad}D0Efix({node.arg1!r}, {node.arg2!r}: {ann})",
                *show_ast(node.arg3, indent + 1)]
    if isinstance(node, L.D0Eapp):
        return [f"{pad}D0Eapp", *show_ast(node.arg1, indent + 1), *show_ast(node.arg2, indent + 1)]
    if isinstance(node, L.D0Eif0):
        return [f"{pad}D0Eif0", *show_ast(node.arg1, indent + 1),
                *show_ast(node.arg2, indent + 1), *show_ast(node.arg3, indent + 1)]
    if isinstance(node, L.D0Elets):
        lines = [f"{pad}D0Elets"]
        decls = node.arg1
        while isinstance(decls, L.fnlist_cons):
            decl = decls.arg1
            ann = f": {L.format_type(decl.ann)}" if decl.ann else ""
            lines.append(f"{pad}  D0Cval({decl.arg1!r}{ann})")
            lines.extend(show_ast(decl.arg2, indent + 2))
            decls = decls.arg2
        lines.append(f"{pad}  in")
        lines.extend(show_ast(node.arg2, indent + 2))
        return lines
    return [f"{pad}{type(node).__name__}"]


def env_names(env) -> list[str]:
    names = []
    while isinstance(env, L.ENVcns):
        names.append(f"{env.arg1}={L.d0val_format(env.arg2)}")
        env = env.arg3
    return names


def trace(source: str) -> None:
    print(f"source: {source}\n")

    print("1. scan (_tokens)")
    try:
        tokens = [(t.kind, t.text) for t in L._tokens(source)]
    except L.LambdaSyntaxError as error:
        print(f"   LambdaSyntaxError line {error.lineno} col {error.offset}: {error.msg}")
        return
    print("   " + " ".join(k if k == t else f"{k}:{t}" for k, t in tokens if k != "EOF") + " EOF\n")

    print("2. parse (d0exp_parse)")
    try:
        ast = L.d0exp_parse(source)
    except L.LambdaSyntaxError as error:
        print(f"   LambdaSyntaxError line {error.lineno} col {error.offset}: {error.msg}")
        print("   JSON-RPC: -32010 'LAMBDA syntax error'")
        return
    print("\n".join("   " + line for line in show_ast(ast)) + "\n")

    print("3. type check (d0exp_typecheck; unifications in order)")
    unify = L._TypeSolver.unify
    steps = []

    def logged(self, left, right, where):
        steps.append(f"   unify {L.format_type(self.apply(left))} = "
                     f"{L.format_type(self.apply(right))}   [{where}]")
        return unify(self, left, right, where)

    L._TypeSolver.unify = logged
    try:
        typ = L.d0exp_typecheck(ast)
    except L.TypeCheckError as error:
        print("\n".join(steps))
        print(f"   TypeCheckError: {error}")
        print("   JSON-RPC: -32011 'LAMBDA type error'")
        return
    finally:
        L._TypeSolver.unify = unify
    print("\n".join(steps))
    print(f"   type: {L.format_type(typ)}\n")

    print("4. evaluate (d0exp_evaluate, call-by-value; env shown innermost first)")
    evaluate = L.d0exp_evaluate
    depth = [0]
    events = []

    def logged_eval(dexp, denv=L.ENVnil()):
        depth[0] += 1
        try:
            value = evaluate(dexp, denv)
        finally:
            depth[0] -= 1
        events.append((depth[0], type(dexp).__name__, env_names(denv), L.d0val_format(value)))
        return value

    L.d0exp_evaluate = logged_eval
    try:
        value = L.d0exp_evaluate(ast)
    finally:
        L.d0exp_evaluate = evaluate
    for level, kind, env, result in events:
        env_text = "{" + ", ".join(env) + "}"
        print(f"   {'  ' * level}{kind:<8} env={env_text:<28} => {result}")
    print(f"   value: {L.d0val_format(value)}\n")

    print("5. compile (A-normal form: every intermediate gets a fresh _vN; runtime prelude omitted)")
    for label, code, marker in (("Python", L.d0exp_compile(ast), "def _lambda_main"),
                                ("JavaScript", L.d0exp_compile_js(ast), "function _lambda_main")):
        lines = code.splitlines()
        start = next(i for i, line in enumerate(lines) if line.startswith(marker))
        print(f"   {label} ({len(lines)} lines total):")
        print("\n".join("     " + line for line in lines[start:] if line))

    print("\n6. JSON-RPC (Assign07 service, real worker process)")
    from serve_lambda import create_lambda_app
    client = create_lambda_app().test_client()
    request = {"jsonrpc": "2.0", "method": "lambda.interpret", "params": {"source": source}, "id": 1}
    response = client.post("/rpc", json=request)
    print(f"   -> {json.dumps(request)}")
    print(f"   <- {json.dumps(response.get_json())}")


if __name__ == "__main__":
    trace(sys.argv[1] if len(sys.argv) > 1 else DEFAULT)
