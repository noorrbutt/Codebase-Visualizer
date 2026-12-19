from __future__ import annotations

import random
from pathlib import Path

import pytest

from app.api.routes.repos import (
    _build_edges,
    _parse_typescript_aliases,
    _normalize_import,
    _parse_go_module_path,
    _resolve_python_absolute_import,
    _resolve_python_relative_import,
    _resolve_relative_import,
)
from app.services.parser import CodeParser


def test_resolve_relative_import_handles_nested_paths_and_extensions():
    module_map = {
        "src.components.Header": "src/components/Header.jsx",
        "src.utils.index": "src/utils/index.ts",
        "src.utils": "src/utils/index.ts",
    }

    assert _resolve_relative_import("src/App.jsx", "./components/Header", module_map) == "src/components/Header.jsx"
    assert _resolve_relative_import("src/pages/Home.jsx", "../utils", module_map) == "src/utils/index.ts"


def test_build_edges_resolves_extension_fallback_and_index_files():
    parsed = {
        "src/App.jsx": ["./components/Header", "./utils"],
        "src/components/Header.jsx": [],
        "src/utils/index.ts": [],
    }

    edges = _build_edges(parsed)

    assert any(edge.source == "src/App.jsx" and edge.target == "src/components/Header.jsx" for edge in edges)
    assert any(edge.source == "src/App.jsx" and edge.target == "src/utils/index.ts" for edge in edges)


def test_go_fixture_resolves_module_import_to_all_non_test_package_files():
    fixture_root = Path(__file__).parent / "fixtures" / "go_sample"
    parser = CodeParser()
    parsed = {}
    for path in sorted(fixture_root.rglob("*.go")):
        relative_path = path.relative_to(fixture_root).as_posix()
        parsed[relative_path] = parser.parse(
            relative_path, path.read_text(encoding="utf-8")
        )["imports"]

    module_path = _parse_go_module_path(
        (fixture_root / "go.mod").read_text(encoding="utf-8")
    )
    edges = _build_edges(parsed, go_module_path=module_path)

    assert {
        (edge.source, edge.target)
        for edge in edges
        if edge.source == "cmd/app/main.go"
    } == {
        ("cmd/app/main.go", "internal/graph/graph.go"),
        ("cmd/app/main.go", "internal/graph/helpers.go"),
    }
    assert all(not edge.target.endswith("_test.go") for edge in edges)


def test_rust_crate_fixture_resolves_mod_and_crate_imports():
    fixture_root = Path(__file__).parent / "fixtures" / "rust_crate"
    parser = CodeParser()
    parsed = {}
    for path in sorted(fixture_root.rglob("*.rs")):
        relative_path = path.relative_to(fixture_root).as_posix()
        parsed[relative_path] = parser.parse(
            relative_path, path.read_text(encoding="utf-8")
        )["imports"]

    edges = _build_edges(parsed)
    edge_pairs = {(edge.source, edge.target) for edge in edges}

    assert {
        ("src/lib.rs", "src/foo/mod.rs"),
        ("src/lib.rs", "src/a.rs"),
        ("src/lib.rs", "src/c.rs"),
        ("src/lib.rs", "src/a/b.rs"),
        ("src/lib.rs", "src/c/d/mod.rs"),
        ("src/a.rs", "src/a/b.rs"),
        ("src/c.rs", "src/c/d/mod.rs"),
    }.issubset(edge_pairs)


def test_jvm_maven_fixture_resolves_unique_java_and_kotlin_imports():
    fixture_root = Path(__file__).parent / "fixtures" / "jvm_maven"
    parser = CodeParser()
    parsed = {}
    for extension in ("*.java", "*.kt"):
        for path in sorted(fixture_root.rglob(extension)):
            relative_path = path.relative_to(fixture_root).as_posix()
            parsed[relative_path] = parser.parse(
                relative_path, path.read_text(encoding="utf-8")
            )["imports"]

    edges = _build_edges(parsed)
    edge_pairs = {(edge.source, edge.target) for edge in edges}

    assert ("src/main/java/com/acme/app/App.java", "src/main/java/com/acme/model/User.java") in edge_pairs
    assert ("src/main/java/com/acme/app/App.java", "src/main/java/com/acme/shared/Tools.java") in edge_pairs
    assert ("src/main/kotlin/com/acme/service/Service.kt", "src/main/kotlin/com/acme/model/Account.kt") in edge_pairs
    assert not any("Duplicate.java" in target for _, target in edge_pairs)


@pytest.mark.parametrize(
    "extension", [".mjs", ".cjs", ".mts", ".cts", ".vue", ".svelte"]
)
def test_build_edges_resolves_new_module_extensions(extension):
    source = "src/App.jsx"
    target = f"src/Feature{extension}"
    import_path = f"./Feature{extension}"
    parsed = {source: [import_path], target: []}

    edges = _build_edges(parsed)

    assert [(edge.source, edge.target) for edge in edges] == [(source, target)]
    assert _normalize_import(f"src/Feature{extension}") == "src.Feature"
    assert _resolve_relative_import(source, import_path, {target: target}) == target


def test_build_edges_prefers_exact_extensions_and_is_deterministic():
    files = [
        ("src/App.jsx", ["./Button", "./Button.css", "./Button", "./Button.css"]),
        ("src/Button.jsx", []),
        ("src/Button.css", []),
    ]
    expected_edges = [
        ("src/App.jsx", "src/Button.css"),
        ("src/App.jsx", "src/Button.jsx"),
    ]

    for seed in range(20):
        shuffled_files = files.copy()
        random.Random(seed).shuffle(shuffled_files)
        parsed = dict(shuffled_files)
        edges = _build_edges(parsed)

        assert [(edge.source, edge.target) for edge in edges] == expected_edges


def test_build_edges_resolves_at_alias_to_src_directory():
    parsed = {
        "src/App.jsx": ["@/utils/api"],
        "src/utils/api.ts": [],
    }

    edges = _build_edges(parsed)

    assert any(edge.source == "src/App.jsx" and edge.target == "src/utils/api.ts" for edge in edges)


def test_build_edges_resolves_bare_imports_using_base_url():
    aliases = _parse_typescript_aliases(
        '{"compilerOptions":{"baseUrl":"src"}}'
    )
    parsed = {
        "src/App.jsx": ["utils/api"],
        "src/utils/api.ts": [],
    }

    edges = _build_edges(parsed, aliases)

    assert aliases == {"*": ["src/*"]}
    assert any(edge.source == "src/App.jsx" and edge.target == "src/utils/api.ts" for edge in edges)


def test_invalid_typescript_config_is_ignored():
    assert _parse_typescript_aliases('{"compilerOptions": {,}}') == {}


def test_typescript_config_paths_resolve_with_base_url_and_jsonc():
    aliases = _parse_typescript_aliases(
        """
        {
          // Root aliases
          "compilerOptions": {
            "baseUrl": ".",
            "paths": {
              "@/*": ["src/*",],
            },
          },
        }
        """
    )

    assert aliases == {"@/*": ["src/*"], "*": ["*"]}


def test_python_absolute_imports_match_source_root_suffixes():
    parsed = {
        "backend/app/api/routes/repos.py": ["app.services.github"],
        "backend/app/services/github.py": [],
    }

    edges = _build_edges(parsed)

    assert any(
        edge.source == "backend/app/api/routes/repos.py"
        and edge.target == "backend/app/services/github.py"
        for edge in edges
    )


def test_python_package_import_resolves_to_init_file():
    parsed = {
        "backend/app/client.py": ["app.api"],
        "backend/app/api/__init__.py": [],
    }

    edges = _build_edges(parsed)

    assert any(
        edge.source == "backend/app/client.py"
        and edge.target == "backend/app/api/__init__.py"
        for edge in edges
    )


def test_python_absolute_suffix_matching_ignores_ambiguous_names():
    module_map = {
        "one.app.models": "one/app/models.py",
        "two.app.models": "two/app/models.py",
    }

    assert _resolve_python_absolute_import("app.models", module_map) is None
    assert _resolve_python_absolute_import("models", module_map) is None
    assert _resolve_python_absolute_import(
        "models", {"backend.app.models": "backend/app/models.py"}
    ) is None


def test_python_single_segment_import_does_not_match_unrelated_nested_module():
    parsed = {
        "consumer.py": ["config"],
        "app/config.py": [],
    }

    assert _build_edges(parsed) == []


def test_python_single_segment_import_resolves_sibling_module():
    parsed = {
        "scripts/run.py": ["utils"],
        "scripts/utils.py": [],
    }

    edges = _build_edges(parsed)

    assert [(edge.source, edge.target) for edge in edges] == [
        ("scripts/run.py", "scripts/utils.py")
    ]


def test_python_single_segment_import_does_not_match_other_directory_module():
    parsed = {
        "other/main.py": ["config"],
        "app/config.py": [],
    }

    assert _build_edges(parsed) == []


@pytest.mark.parametrize(
    ("target", "expected_target"),
    [
        ("config.py", "config.py"),
        ("src/config.py", "src/config.py"),
    ],
)
def test_python_single_segment_import_resolves_at_project_roots(
    target, expected_target
):
    parsed = {
        "consumer.py": ["config"],
        target: [],
    }

    edges = _build_edges(parsed)

    assert [(edge.source, edge.target) for edge in edges] == [
        ("consumer.py", expected_target)
    ]


def test_python_relative_imports_use_package_levels_and_submodules():
    module_map = {
        "backend.app.api.routes.helpers": "backend/app/api/routes/helpers.py",
        "backend.app.models": "backend/app/models/__init__.py",
        "backend.app.services.github": "backend/app/services/github.py",
        "backend.app.services": "backend/app/services/__init__.py",
    }

    assert (
        _resolve_python_relative_import(
            "backend/app/api/routes/repos.py", ".helpers", module_map
        )
        == "backend/app/api/routes/helpers.py"
    )
    assert (
        _resolve_python_relative_import(
            "backend/app/api/routes/repos.py", "...models", module_map
        )
        == "backend/app/models/__init__.py"
    )
    assert (
        _resolve_python_relative_import(
            "backend/app/api/routes/repos.py", "...services.github", module_map
        )
        == "backend/app/services/github.py"
    )


def test_python_from_import_resolves_submodule_candidates():
    parser = CodeParser()
    imports = parser.parse("backend/app/client.py", "from app import services\n")[
        "imports"
    ]
    parsed = {
        "backend/app/client.py": imports,
        "backend/app/__init__.py": [],
        "backend/app/services.py": [],
    }

    edges = _build_edges(parsed)

    assert any(
        edge.source == "backend/app/client.py"
        and edge.target == "backend/app/services.py"
        for edge in edges
    )


def test_python_relative_from_import_resolves_submodule_candidates():
    imports = CodeParser().parse(
        "backend/app/client.py", "from . import services\n"
    )["imports"]
    parsed = {
        "backend/app/client.py": imports,
        "backend/app/__init__.py": [],
        "backend/app/services.py": [],
    }

    edges = _build_edges(parsed)

    assert any(
        edge.source == "backend/app/client.py"
        and edge.target == "backend/app/services.py"
        for edge in edges
    )
