"""Releases are built with an older Python than the newest one, which looks at annotations at once. Python 3.14 only does it
when somebody asks, so a mistake there is not seen on a computer with that."""

import ast
import builtins
from pathlib import Path

ROOT = Path(__file__).parent.parent
FILES = [path for folder in ("converter", "sources", "tools") for path in (ROOT / folder).rglob("*.py")] + [ROOT / "app.py"]


def _bound(node):
    """The names that a statement gives a value, without those inside of functions and classes."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return {node.name}
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return {(name.asname or name.name).split(".")[0] for name in node.names}
    if isinstance(node, ast.Name):
        return {node.id} if isinstance(node.ctx, ast.Store) else set()
    if isinstance(node, ast.AnnAssign) and not node.value:
        return set()
    own = {node.name} if isinstance(node, ast.ExceptHandler) and node.name else set()
    return own.union(*map(_bound, ast.iter_child_nodes(node)))


def _names(node):
    return {name.id for name in ast.walk(node) if isinstance(name, ast.Name)} if node else set()


def _asked(node):
    """The names in the annotations of a function."""
    every = [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs, node.args.vararg, node.args.kwarg]
    return _names(node.returns).union(*(_names(one.annotation) for one in every if one))


def problems(source):
    """(line, name) of annotations with a name that is not there yet, or that is something else in the class by then."""
    found, tree = [], ast.parse(source)

    def look(body, known, own=None):
        """own has the names of the class whose body this is."""
        for node in body:
            asked = set()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                asked = _asked(node)
            elif isinstance(node, ast.AnnAssign):
                if own is not None and node.value:
                    own |= _bound(node.target)          # it has its value before the annotation is looked at
                asked = _names(node.annotation)
            elif isinstance(node, ast.ClassDef):
                look(node.body, known, set())
            elif isinstance(node, (ast.If, ast.Try, ast.With)):
                look([one for one in ast.iter_child_nodes(node) if isinstance(one, ast.stmt)], known, own)
            hidden = own & known if own else set()
            found.extend((node.lineno, name) for name in sorted(asked & hidden | asked - known - (own or set())))
            (known if own is None else own).update(_bound(node))
    look(tree.body, set(dir(builtins)) | {"__file__", "__name__"})
    return found


def test_annotations_work_at_once():
    assert {str(path.relative_to(ROOT)): some for path in FILES if (some := problems(path.read_text(encoding="utf-8")))} == {}


def test_the_check_finds_them():
    assert problems("import copying\nclass A:\n    copying: copying.State | None = None\n") == [(3, "copying")]
    assert problems("class A:\n    one: Later = None\nclass Later:\n    pass\n") == [(2, "Later")]
    assert problems("def one(a: Later) -> int:\n    pass\nclass Later:\n    pass\n") == [(1, "Later")]
    assert not problems("import copying\nclass A:\n    a: copying.State = None\n    b: int = 0\n    def c(self, d: str): pass\n")
