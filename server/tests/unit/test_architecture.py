"""Module boundaries from the blueprint (section 7.4), checked on imports."""

import ast
from pathlib import Path

APP = Path(__file__).parents[2] / "app"

# Composition roots and pre-Atlas tooling: allowed to know about legacy code.
LEGACY_IMPORTERS = ("app.main", "app.model_registry", "app.experiments")


def _within(name: str, package: str) -> bool:
    return name == package or name.startswith(package + ".")


def _module_name(path: Path) -> str:
    parts = path.relative_to(APP.parent).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _imports(source: str, module: str, is_package: bool) -> set[str]:
    """Every absolute dotted name imported, including ``from a import b`` as a.b."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                drop = node.level - 1 if is_package else node.level
                parents = module.split(".")
                prefix = ".".join(parents[: len(parents) - drop])
                base = f"{prefix}.{base}" if base else prefix
            found |= {base} | {f"{base}.{alias.name}" for alias in node.names}
    return found


def _is_submodule(name: str) -> bool:
    path = APP.parent.joinpath(*name.split("."))
    return path.is_dir() or path.with_suffix(".py").is_file()


def _violations(module: str, imported: set[str]) -> list[str]:
    problems = []
    for name in imported:
        if _within(name, "app.legacy") and not any(
            _within(module, allowed) for allowed in (*LEGACY_IMPORTERS, "app.legacy")
        ):
            problems.append(f"{module} imports frozen legacy code: {name}")
        if _within(module, "app.shared") and _within(name, "app.modules"):
            problems.append(f"{module} (shared) depends on a domain module: {name}")
        if _within(module, "app.modules") and name.startswith("app.modules."):
            own, target = module.split(".")[2:3], name.split(".")[2]
            if own != [target] and len(name.split(".")) > 3 and _is_submodule(name):
                problems.append(f"{module} reaches into another module: {name}")
    return problems


def test_module_boundaries():
    problems = []
    for path in sorted(APP.rglob("*.py")):
        module = _module_name(path)
        source = path.read_text(encoding="utf-8")
        problems += _violations(module, _imports(source, module, path.name == "__init__.py"))
    assert problems == []


def test_boundary_check_detects_violations():
    legacy = _imports("from app.legacy.documents.models.job import Job", "x", False)
    assert _violations("app.modules.actions.service", legacy)
    assert _violations("app.shared.clock", {"app.modules.actions"})
    assert not _violations("app.modules.attempts.service", {"app.modules.actions.Action"})
    assert _imports("from ..actions import x", "app.modules.attempts.service", False) == {
        "app.modules.actions",
        "app.modules.actions.x",
    }
