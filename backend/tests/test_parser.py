import asyncio
from types import SimpleNamespace

import app.services.parser as parser_module
import app.api.routes.repos as repos_module
from app.api.routes.repos import _build_edges
from app.exceptions import RepoParseError
from app.services.github import GithubService
from app.services.parser import CodeParser

import pytest


def test_parse_python_imports():
    parser = CodeParser()
    result = parser.parse(
        "main.py",
        "from fastapi import APIRouter\nimport os\n",
    )

    assert result["language"] == "python"
    assert "fastapi" in result["imports"]
    assert "os" not in result["imports"]


def test_parse_multiline_python_from_imports_includes_submodules():
    imports = CodeParser().parse(
        "main.py",
        "from app.services import (\n    ai,\n    github,\n)\n",
    )["imports"]

    assert imports == [
        "app.services",
        "app.services.ai",
        "app.services.github",
    ]


def test_parse_python_ignores_imports_in_docstrings_and_comments():
    imports = CodeParser().parse(
        "main.py",
        '"""import fake_module\nfrom fake_package import fake_submodule"""\n'
        "# import also_fake\nimport real_module\n",
    )["imports"]

    assert imports == ["real_module"]


def test_parse_python_relative_from_import_keeps_leading_dots():
    imports = CodeParser().parse(
        "main.py",
        "from . import sibling\nfrom ..package import module\n",
    )["imports"]

    assert imports == [".", ".sibling", "..package", "..package.module"]


@pytest.mark.parametrize(
    "content",
    [
        "1+" * 5000 + "1",
        "value = \x00",
    ],
)
def test_parse_python_falls_back_for_unusual_ast_errors(content):
    result = CodeParser().parse("broken.py", content)

    assert result["language"] == "python"
    assert isinstance(result["imports"], list)


@pytest.mark.parametrize("error_type", [ValueError, RecursionError, MemoryError])
def test_parse_python_uses_regex_fallback_for_ast_errors(monkeypatch, error_type):
    def fail_ast_parse(content):
        raise error_type("AST parsing failed")

    monkeypatch.setattr(
        parser_module, "ast", SimpleNamespace(parse=fail_ast_parse)
    )

    assert CodeParser().parse("broken.py", "import fallback_module\n")["imports"] == [
        "fallback_module"
    ]


def test_repo_analysis_applies_failed_file_threshold_to_parse_errors(monkeypatch):
    file_paths = [f"src/file_{index}.py" for index in range(20)]
    failed_parse_paths = set(file_paths[:3])
    tree_items = [{"path": path} for path in file_paths]
    contents = {path: "content" for path in file_paths}
    marked_failures = []

    monkeypatch.setattr(
        repos_module, "_set_repo_analysis_stage", lambda *args: None
    )
    monkeypatch.setattr(
        repos_module, "_get_or_store_repo_commit_sha", lambda *args: "a" * 40
    )
    monkeypatch.setattr(
        repos_module.github_service,
        "parse_repo_url",
        lambda url: ("owner", "repo", "main", None),
    )
    monkeypatch.setattr(
        repos_module.github_service, "get_file_tree", lambda *args: tree_items
    )
    monkeypatch.setattr(
        repos_module, "_update_repo_fetch_progress", lambda *args: None
    )
    monkeypatch.setattr(
        repos_module.github_service,
        "fetch_files_concurrent",
        lambda *args, **kwargs: (contents, []),
    )

    def parse_file(path, content):
        if path in failed_parse_paths:
            raise ValueError("unparseable file")
        return {"language": "python", "line_count": 1, "imports": []}

    monkeypatch.setattr(repos_module.code_parser, "parse", parse_file)
    monkeypatch.setattr(
        repos_module,
        "_mark_repo_analysis_failed",
        lambda repo_id, message: marked_failures.append((repo_id, message)),
    )

    asyncio.run(
        repos_module._build_repo_analysis(
            123, "owner", "repo", "https://github.com/owner/repo", "main"
        )
    )

    assert marked_failures == [
        (
            123,
            "Failed to process 3 of 20 repository files; "
            "more than 10% could not be processed.",
        )
    ]


def test_parse_js_imports():
    parser = CodeParser()
    result = parser.parse(
        "src/App.jsx",
        "import { useState } from \"react\"\nimport App from \"./App\"\n",
    )

    assert result["language"] == "javascript"
    assert "react" in result["imports"]
    assert "./App" in result["imports"]


@pytest.mark.parametrize(
    ("extension", "expected_language"),
    [
        (".js", "javascript"),
        (".jsx", "javascript"),
        (".mjs", "javascript"),
        (".cjs", "javascript"),
        (".ts", "typescript"),
        (".tsx", "typescript"),
        (".mts", "typescript"),
        (".cts", "typescript"),
    ],
)
def test_parse_javascript_and_typescript_extensions(extension, expected_language):
    result = CodeParser().parse(f"src/file{extension}", "")

    assert result["language"] == expected_language


def test_parse_js_dynamic_import_and_ignores_comment_imports():
    imports = CodeParser().parse(
        "src/App.jsx",
        "// import('./commented-out')\n"
        "/* import('./also-commented') */\n"
        'const url = "https://example.com/a//b";\n'
        "const page = import('./Page');\n",
    )["imports"]

    assert imports == ["./Page"]


def test_parse_go_imports_with_tree_sitter():
    result = CodeParser().parse(
        "cmd/main.go",
        'package main\nimport "fmt"\nimport graph "example.com/visualizer/internal/graph"\n',
    )

    assert result["language"] == "go"
    assert result["imports"] == ["fmt", "example.com/visualizer/internal/graph"]


def test_parse_rust_mod_and_crate_use_declarations():
    result = CodeParser().parse(
        "src/lib.rs",
        "mod foo;\nuse crate::a::b;\nuse crate::{c, d::e};\nuse std::fmt;\n",
    )

    assert result["language"] == "rust"
    assert result["imports"] == [
        "mod:foo",
        "crate::a::b",
        "crate::c",
        "crate::d::e",
    ]


@pytest.mark.parametrize(
    ("file_path", "content", "expected_language", "expected_imports"),
    [
        (
            "src/main/java/com/acme/App.java",
            "/* import fake.Type; */\n"
            "import com.acme.User;\n"
            "import static com.acme.Tools.run;\n"
            "import static com.acme.Tools.*;\n"
            "import java.util.List;\n"
            "import javax.inject.Inject;\n"
            "import kotlin.Unit;\n",
            "java",
            ["com.acme.User", "com.acme.Tools"],
        ),
        (
            "src/main/kotlin/com/acme/App.kt",
            "import com.acme.User as Person\n"
            "import kotlin.collections.List\n"
            "import javax.inject.Inject\n",
            "kotlin",
            ["com.acme.User"],
        ),
    ],
)
def test_parse_java_and_kotlin_imports(
    file_path, content, expected_language, expected_imports
):
    result = CodeParser().parse(file_path, content)

    assert result["language"] == expected_language
    assert result["imports"] == expected_imports


def test_parse_js_ignores_import_keywords_inside_string_literals():
    imports = CodeParser().parse(
        "src/App.mjs",
        'const example = "from \'./fake\' import \'./fake2\'";\n'
        'import "./real";\n'
        'const module = require("./required");\n'
        'const page = import("./dynamic");\n',
    )["imports"]

    assert set(imports) == {"./real", "./required", "./dynamic"}


@pytest.mark.parametrize("extension", [".vue", ".svelte"])
def test_parse_component_scripts_without_scanning_markup(extension):
    result = CodeParser().parse(
        f"src/Component{extension}",
        '<template>import "./template-only"</template>\n'
        '<script lang="ts">import Component from "./Component"; '
        'const example = "from \'./fake\'";</script>\n'
        '<style>.item { color: red; }</style>',
    )

    assert result["language"] == "javascript"
    assert result["imports"] == ["./Component"]


def test_parse_relative_import_resolution():
    parsed = {
        "src/App.jsx": ["./components/Header"],
        "src/components/Header.jsx": [],
    }
    edges = _build_edges(parsed)

    assert any(
        edge.source == "src/App.jsx" and edge.target == "src/components/Header.jsx"
        for edge in edges
    )


def test_line_count():
    parser = CodeParser()
    result = parser.parse("foo.py", "one\ntwo\nthree\nfour\nfive\n")

    assert result["line_count"] == 6


def test_unsupported_extension():
    parser = CodeParser()
    result = parser.parse("data.json", '{"hello": "world"}')

    assert result["language"] == "text"
    assert result["imports"] == []


def test_parse_repo_url_rejects_invalid_owner_or_repo():
    service = GithubService()

    with pytest.raises(RepoParseError):
        service.parse_repo_url("https://github.com/bad!/repo")

    with pytest.raises(RepoParseError):
        service.parse_repo_url("https://github.com/owner/bad repo")
