from __future__ import annotations

import ast
import re
import sys
from pathlib import Path
from typing import Callable

import tree_sitter_go
import tree_sitter_rust
from tree_sitter import Language, Parser
from app.logging import get_logger

logger = get_logger(__name__)
PYTHON_STDLIB = sys.stdlib_module_names
GO_LANGUAGE = Language(tree_sitter_go.language())
RUST_LANGUAGE = Language(tree_sitter_rust.language())


class CodeParser:
    def __init__(self) -> None:
        self._import_extractors: dict[str, Callable[[str], list[str]]] = {
            ".py": self._parse_python,
            ".ts": self._parse_js_ts,
            ".tsx": self._parse_js_ts,
            ".mts": self._parse_js_ts,
            ".cts": self._parse_js_ts,
            ".js": self._parse_js_ts,
            ".jsx": self._parse_js_ts,
            ".mjs": self._parse_js_ts,
            ".cjs": self._parse_js_ts,
            ".vue": self._parse_component_script,
            ".svelte": self._parse_component_script,
            ".go": self._parse_go,
            ".rs": self._parse_rust,
            ".java": self._parse_jvm_imports,
            ".kt": self._parse_jvm_imports,
            ".html": self._parse_html,
            ".css": self._parse_css,
            ".md": lambda content: [],
        }
        self._languages_by_extension = {
            ".py": "python",
            ".ts": "typescript",
            ".tsx": "typescript",
            ".mts": "typescript",
            ".cts": "typescript",
            ".js": "javascript",
            ".jsx": "javascript",
            ".mjs": "javascript",
            ".cjs": "javascript",
            ".vue": "javascript",
            ".svelte": "javascript",
            ".go": "go",
            ".rs": "rust",
            ".java": "java",
            ".kt": "kotlin",
            ".html": "html",
            ".css": "css",
            ".md": "markdown",
        }

    def parse(self, file_path: str, content: str) -> dict:
        extension = Path(file_path).suffix.lower()
        line_count = content.count("\n") + (0 if content == "" else 1)
        language = self._languages_by_extension.get(extension, "text")
        extractor = self._import_extractors.get(extension)
        imports = extractor(content) if extractor else []

        logger.debug("Parsed {} -> {} imports", file_path, len(imports))

        return {
            "language": language,
            "line_count": line_count,
            "imports": imports,
        }

    def _parse_go(self, content: str) -> list[str]:
        tree = Parser(GO_LANGUAGE).parse(content.encode("utf-8"))
        imports = []
        nodes = [tree.root_node]
        while nodes:
            node = nodes.pop()
            if node.type == "import_spec":
                path_node = node.child_by_field_name("path")
                if path_node is not None:
                    import_literal = path_node.text.decode("utf-8")
                    try:
                        import_path = ast.literal_eval(import_literal)
                    except (SyntaxError, ValueError):
                        import_path = import_literal.strip('"`')
                    if isinstance(import_path, str) and import_path:
                        imports.append(import_path)
            nodes.extend(reversed(node.named_children))
        return list(dict.fromkeys(imports))

    def _parse_rust(self, content: str) -> list[str]:
        tree = Parser(RUST_LANGUAGE).parse(content.encode("utf-8"))
        imports = []
        nodes = [tree.root_node]
        while nodes:
            node = nodes.pop()
            if node.type == "mod_item" and node.child_by_field_name("body") is None:
                name = node.child_by_field_name("name")
                if name is not None:
                    imports.append(f"mod:{name.text.decode('utf-8').removeprefix('r#')}")
            elif node.type == "use_declaration":
                argument = node.child_by_field_name("argument")
                if argument is not None:
                    imports.extend(self._expand_rust_use(argument))
                continue
            nodes.extend(reversed(node.named_children))
        return list(dict.fromkeys(imports))

    def _expand_rust_use(self, node, prefix: str = "") -> list[str]:
        if node.type == "scoped_use_list":
            path = node.child_by_field_name("path")
            use_list = node.child_by_field_name("list")
            if path is None or use_list is None:
                return []
            base = "::".join(part for part in (prefix, path.text.decode("utf-8")) if part)
            return [
                import_path
                for child in use_list.named_children
                for import_path in self._expand_rust_use(child, base)
            ]

        if node.type == "use_list":
            return [
                import_path
                for child in node.named_children
                for import_path in self._expand_rust_use(child, prefix)
            ]

        if node.type == "use_as_clause":
            path = node.child_by_field_name("path")
            if path is None:
                return []
            node = path

        if node.type == "use_wildcard":
            path = node.text.decode("utf-8").rsplit("::*", 1)[0]
        elif node.type == "self":
            path = ""
        else:
            path = node.text.decode("utf-8")

        path = "::".join(
            part.removeprefix("r#")
            for part in path.split("::")
            if part and part != "self"
        )
        import_path = "::".join(part for part in (prefix, path) if part)
        if import_path.startswith("crate::"):
            return [import_path]
        return []

    def _parse_jvm_imports(self, content: str) -> list[str]:
        imports = []
        in_block_comment = False
        import_pattern = re.compile(
            r"^\s*import\s+(static\s+)?([A-Za-z0-9_.$`*]+)"
            r"(?:\s+as\s+[A-Za-z0-9_`]+)?\s*;?\s*$"
        )

        for line in content.splitlines():
            visible_line = []
            index = 0
            while index < len(line):
                if in_block_comment:
                    comment_end = line.find("*/", index)
                    if comment_end == -1:
                        break
                    in_block_comment = False
                    index = comment_end + 2
                elif line.startswith("//", index):
                    break
                elif line.startswith("/*", index):
                    in_block_comment = True
                    index += 2
                else:
                    visible_line.append(line[index])
                    index += 1

            match = import_pattern.match("".join(visible_line))
            if not match:
                continue

            import_path = match.group(2).replace("`", "")
            if import_path.endswith(".*"):
                if match.group(1):
                    import_path = import_path[:-2]
                else:
                    continue
            elif match.group(1):
                import_path = import_path.rsplit(".", 1)[0]
            if import_path.startswith(("java.", "javax.", "kotlin.")):
                continue
            imports.append(import_path)

        return list(dict.fromkeys(imports))

    def _parse_python(self, content: str) -> list[str]:
        try:
            tree = ast.parse(content)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            return self._parse_python_regex(content)

        imports: list[str] = []
        import_nodes = sorted(
            (node for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))),
            key=lambda node: (node.lineno, node.col_offset),
        )
        for node in import_nodes:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    module = alias.name
                    if module.split(".")[0] not in PYTHON_STDLIB:
                        imports.append(module)
                continue

            module = "." * node.level + (node.module or "")
            if not module.startswith(".") and module.split(".")[0] in PYTHON_STDLIB:
                continue
            if module:
                imports.append(module)
            for alias in node.names:
                if alias.name == "*":
                    continue
                submodule = (
                    f"{module}{alias.name}"
                    if module.endswith(".")
                    else f"{module}.{alias.name}"
                    if module
                    else alias.name
                )
                imports.append(submodule)

        return list(dict.fromkeys(item for item in imports if item))

    def _parse_python_regex(self, content: str) -> list[str]:
        imports: list[str] = []
        pattern = re.compile(
            r"^\s*(?:from\s+([a-zA-Z0-9_.]+)\s+import\s+([^\r\n]+)|import\s+(.+))",
            re.MULTILINE,
        )

        for match in pattern.finditer(content):
            module = (match.group(1) or match.group(3) or "").strip()
            if not module:
                continue

            if not match.group(1):
                for token in module.split(","):
                    token = token.strip().split(" ")[0]
                    if not token or token.startswith("."):
                        imports.append(token)
                        continue

                    root = token.split(".")[0]
                    if root not in PYTHON_STDLIB:
                        imports.append(token)
                continue

            if not module.startswith(".") and module.split(".")[0] in PYTHON_STDLIB:
                continue
            imports.append(module)
            imported_names = match.group(2).split("#", 1)[0].strip().strip("()")
            for name in imported_names.split(","):
                name = name.strip().split(" as ")[0].strip()
                if name and name != "*":
                    imports.append(
                        f"{module}{name}" if module.endswith(".") else f"{module}.{name}"
                    )

        return list(dict.fromkeys([item for item in imports if item]))

    def _parse_js_ts(self, content: str) -> list[str]:
        imports: list[str] = []
        content = self._strip_js_comments(content)
        code = self._strip_js_string_literals(content)
        patterns = [
            re.compile(r"\bfrom\s+(['\"])[^'\"\r\n]*\1"),
            re.compile(r"\bimport\s+(['\"])[^'\"\r\n]*\1"),
            re.compile(r"\brequire\(\s*(['\"])[^'\"\r\n]*\1\s*\)"),
            re.compile(r"\bimport\(\s*(['\"])[^'\"\r\n]*\1\s*\)"),
        ]

        for pattern in patterns:
            for match in pattern.finditer(code):
                source_start = match.start(1) + 1
                source_end = code.find(match.group(1), source_start)
                source = content[source_start:source_end].strip()
                if source:
                    imports.append(source)

        return list(dict.fromkeys(imports))

    def _parse_component_script(self, content: str) -> list[str]:
        scripts = re.findall(
            r"<script\b[^>]*>(.*?)</script\s*>",
            content,
            flags=re.IGNORECASE | re.DOTALL,
        )
        return self._parse_js_ts("\n".join(scripts))

    def _strip_js_string_literals(self, content: str) -> str:
        result: list[str] = []
        index = 0
        quote: str | None = None

        while index < len(content):
            char = content[index]

            if quote is not None:
                if char == "\\" and index + 1 < len(content):
                    result.append(" ")
                    index += 1
                    result.append("\n" if content[index] == "\n" else " ")
                elif char == quote:
                    quote = None
                    result.append(char)
                else:
                    result.append("\n" if char == "\n" else " ")
                index += 1
                continue

            if char in {"'", '"', "`"}:
                quote = char
            result.append(char)
            index += 1

        return "".join(result)

    def _strip_js_comments(self, content: str) -> str:
        result: list[str] = []
        index = 0
        quote: str | None = None
        while index < len(content):
            char = content[index]

            if quote is not None:
                result.append(char)
                if char == "\\" and index + 1 < len(content):
                    index += 1
                    result.append(content[index])
                elif char == quote:
                    quote = None
                index += 1
                continue

            if char in {"'", '"', "`"}:
                quote = char
                result.append(char)
                index += 1
                continue

            if content.startswith("//", index):
                while index < len(content) and content[index] not in "\r\n":
                    result.append(" ")
                    index += 1
                continue

            if content.startswith("/*", index):
                result.extend((" ", " "))
                index += 2
                while index < len(content) and not content.startswith("*/", index):
                    result.append("\n" if content[index] == "\n" else " ")
                    index += 1
                if index < len(content):
                    result.extend((" ", " "))
                    index += 2
                continue

            result.append(char)
            index += 1

        return "".join(result)

    def _parse_html(self, content: str) -> list[str]:
        imports: list[str] = []
        script_pattern = re.compile(r"<script[^>]+src=[\'\"]([^\'\"]+)[\'\"]", re.IGNORECASE)
        link_pattern = re.compile(r"<link[^>]+href=[\'\"]([^\'\"]+)[\'\"]", re.IGNORECASE)

        for match in script_pattern.finditer(content):
            imports.append(match.group(1).strip())

        for match in link_pattern.finditer(content):
            imports.append(match.group(1).strip())

        return list(dict.fromkeys([value for value in imports if value]))

    def _parse_css(self, content: str) -> list[str]:
        imports: list[str] = []
        pattern = re.compile(r"@import\s+(?:url\()?['\"]([^'\"]+)['\"]\)?;?", re.IGNORECASE)

        for match in pattern.finditer(content):
            imports.append(match.group(1).strip())

        return list(dict.fromkeys([value for value in imports if value]))
