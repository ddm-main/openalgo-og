"""A broker plugin never imports another broker's plugin.

A plugin built by copying its family member keeps working while it reads that
member's mapping, until the member changes for its own broker. Shared family
code goes into a module both import, listed in SHARED_FAMILY_MODULES.
"""

import ast
from pathlib import Path

BROKER_ROOT = Path(__file__).resolve().parent.parent / "broker"
SHARED_FAMILY_MODULES: frozenset[str] = frozenset()


def plugin_names(root: Path) -> list[str]:
    return sorted(
        path.name for path in root.iterdir() if path.is_dir() and (path / "plugin.json").is_file()
    )


def imported_modules(source: Path) -> list[str]:
    tree = ast.parse(source.read_text(encoding="utf-8-sig"), filename=str(source))
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            modules.append(node.module)
    return modules


def foreign_imports(root: Path, plugin: str) -> list[str]:
    plugins = set(plugin_names(root))
    found = []
    for source in sorted((root / plugin).rglob("*.py")):
        for module in imported_modules(source):
            parts = module.split(".")
            if len(parts) < 2 or parts[0] != "broker":
                continue
            other = parts[1]
            if other in plugins and other != plugin and other not in SHARED_FAMILY_MODULES:
                found.append(f"{source.relative_to(root).as_posix()} imports {module}")
    return found


def test_every_plugin_is_found():
    plugins = plugin_names(BROKER_ROOT)
    assert set(plugins) == {
        "kotak",
        "angel",
        "dhan",
        "dhan_sandbox",
        "fyers",
        "hdfcsecurities",
        "hdfcsky",
        "shoonya",
        "upstox",
        "zerodha",
    }


def test_no_plugin_imports_another_plugin():
    offending = [
        line
        for plugin in plugin_names(BROKER_ROOT)
        for line in foreign_imports(BROKER_ROOT, plugin)
    ]
    assert offending == []


def test_a_foreign_import_is_reported(tmp_path):
    for name in ("alpha", "beta"):
        (tmp_path / name / "mapping").mkdir(parents=True)
        (tmp_path / name / "plugin.json").write_text("{}", encoding="utf-8")
    (tmp_path / "alpha" / "mapping" / "order_data.py").write_text(
        "from broker.beta.mapping.transform_data import map_exchange\nimport broker.alpha.api\n",
        encoding="utf-8",
    )

    assert foreign_imports(tmp_path, "alpha") == [
        "alpha/mapping/order_data.py imports broker.beta.mapping.transform_data"
    ]
    assert foreign_imports(tmp_path, "beta") == []


def test_local_plugin_interfaces():
    from importlib import import_module

    from flask import Flask

    from utils.plugin_loader import load_broker_auth_functions, load_broker_capabilities
    from websocket_proxy.broker_factory import BROKER_ADAPTERS

    names = set(plugin_names(BROKER_ROOT))
    app = Flask(__name__, root_path=str(BROKER_ROOT.parent))
    with app.app_context():
        assert set(load_broker_capabilities()) == names
        auth = load_broker_auth_functions()
        for name in names:
            assert callable(auth.get(f"{name}_auth")), name
            orders = import_module(f"broker.{name}.api.order_api")
            for method in ("place_order_api", "cancel_order", "modify_order"):
                assert callable(getattr(orders, method)), name
            import_module(f"broker.{name}.api.data")
    assert set(BROKER_ADAPTERS) == names
    assert BROKER_ADAPTERS["dhan"] is not BROKER_ADAPTERS["dhan_sandbox"]
