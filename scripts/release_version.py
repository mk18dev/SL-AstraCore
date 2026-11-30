"""Print the package version declared in pyproject.toml.

The project version is dynamic: setuptools reads it from ``astra.__version__`` so that
the package is not imported just to learn its own number. That means ``project.version``
is absent from pyproject.toml, and the release workflow's plain ``tomllib`` lookup raised
``KeyError`` and failed the publish job after a successful build.

The publish job has no runtime dependencies installed, so importing ``astra`` is not an
option either. This resolves the declared attribute by parsing the module source, which
is the same literal setuptools reads.
"""

import ast
import sys
import tomllib
from pathlib import Path


def project_version(root: Path = Path(".")) -> str:
    pyproject = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    project = pyproject["project"]

    if "version" in project:
        return str(project["version"])

    if "version" not in project.get("dynamic", []):
        raise SystemExit("pyproject declares neither project.version nor a dynamic version")

    dynamic = pyproject.get("tool", {}).get("setuptools", {}).get("dynamic", {})
    dotted = dynamic.get("version", {}).get("attr")
    if not dotted:
        raise SystemExit("version is dynamic but no [tool.setuptools.dynamic] attr is declared")

    module_name, _, attribute = dotted.rpartition(".")
    base = root.joinpath(*module_name.split("."))
    # `astra.__version__` may live in a module or in a package's __init__.
    candidates = [base.with_suffix(".py"), base / "__init__.py"]
    source = next((path for path in candidates if path.is_file()), None)
    if source is None:
        raise SystemExit(f"cannot find the module that defines {dotted}")
    tree = ast.parse(source.read_text(encoding="utf-8"))

    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        if not any(isinstance(target, ast.Name) and target.id == attribute for target in node.targets):
            continue
        value = ast.literal_eval(node.value)
        if isinstance(value, str) and value:
            return value

    raise SystemExit(f"{source} does not assign a string literal to {attribute}")


if __name__ == "__main__":
    print(project_version(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")))
