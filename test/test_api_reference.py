# --------------------------------------------------------------------------------------------------
# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 cpdocs developers
# --------------------------------------------------------------------------------------------------
from __future__ import annotations

import hashlib
import html
import json
import pathlib
import re
import shutil

import pytest

import conftest
import cpdocs.config
import cpdocs.contract
import cpdocs.languages.cpp.extract
import cpdocs.languages.python.extract
import cpdocs.languages.rust.extract
import cpdocs.model
import cpdocs.rendering.common
import cpdocs.rendering.html
import cpdocs.resources


def test_cpp_semantic_profiles_merge_conditional_api(tmp_path: pathlib.Path) -> None:
    clang = shutil.which("clang++") or shutil.which("clang")
    if clang is None:
        pytest.skip("Clang is required for the semantic API backend")

    include = tmp_path / "include"
    include.mkdir()
    (include / "dice.hpp").write_text(conftest.fixture_text("conditional-api.hpp"), encoding="utf-8")

    graphs = []
    for feature_set, defines in (("cpu", ()), ("cuda", ("USE_CUDA=1",))):
        graph = cpdocs.languages.cpp.extract.extract_clang_graph(
            project="dice",
            version="main",
            project_root=tmp_path,
            language="cpp",
            api_roots=[include],
            parse=cpdocs.contract.ParseOptions(
                standard="c++20", include=(), system_include=(), define=defines, flags=(), compile_database=None
            ),
            feature_set=feature_set,
            clang_executable=clang,
            work_directory=tmp_path / "work" / feature_set,
        )
        for entity in graph.entities.values():
            entity.feature_sets.append(feature_set)
        graphs.append((feature_set, graph))

    merged = cpdocs.model.merge_graphs(graphs, project="dice", version="main", language="cpp")
    foo = merged.entities[cpdocs.model.stable_entity_id("cpp", "function", "dice::foo")]
    assert {signature.compact for signature in foo.signatures} == {"(cpu_view)", "(cuda_view)"}
    assert set(foo.feature_sets) == {"cpu", "cuda"}
    backend_name = merged.entities[cpdocs.model.stable_entity_id("cpp", "function", "dice::backend_name")]
    assert backend_name.signatures[0].attributes == (
        cpdocs.model.ApiAttribute(name="nodiscard", spelling="[[nodiscard]]"),
    )
    assert cpdocs.model.stable_entity_id("cpp", "method", "visible::yes") in merged.entities
    assert cpdocs.model.stable_entity_id("cpp", "method", "visible::no") not in merged.entities

    macro = merged.entities[cpdocs.model.stable_entity_id("cpp", "macro", "DICE_BACKEND")]
    assert set(macro.feature_sets) == {"cpu", "cuda"}
    assert set(macro.properties) == {'"cpu"', '"cuda"'}
    assert macro.source is not None and macro.source.path == "dice.hpp"


def test_python_backend_uses_same_graph_model(tmp_path: pathlib.Path) -> None:
    package = tmp_path / "src" / "dice"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(
        '"""Dice package."""\nfrom .core import Solver\n__all__ = ["Solver"]\n', encoding="utf-8"
    )
    (package / "core.py").write_text(conftest.fixture_text("python-public-api.py"), encoding="utf-8")

    graph = cpdocs.languages.python.extract.build_python_graph(
        project_root=tmp_path, package_root=package, package="dice", version="main"
    )
    assert graph.entities[cpdocs.model.stable_entity_id("python", "package", "dice")].documentation == "Dice package."
    reader = graph.entities[cpdocs.model.stable_entity_id("python", "protocol", "dice.core.Reader")]
    assert reader.kind == "protocol"
    constructor = graph.entities[cpdocs.model.stable_entity_id("python", "constructor", "dice.core.Solver.__init__")]
    assert constructor.signatures[0].parameters[0].type == "int"
    solve = graph.entities[cpdocs.model.stable_entity_id("python", "method", "dice.core.Solver.solve")]
    # The implicit ``self`` is not part of the documented signature.
    assert {signature.compact for signature in solve.signatures} == {"(int)", "(float)"}


def test_python_api_types_are_linked_from_signatures_and_documentation(tmp_path: pathlib.Path) -> None:
    package = tmp_path / "src" / "vault"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(
        '''"""Vault package."""
import enum


class Algorithm(enum.Enum):
    """An encryption algorithm."""

    ARGON2 = "argon2"


class MissingSecret(Exception):
    """A secret is a placeholder."""


class UnsafeOutput(Exception):
    """The output path is unsafe."""


def secret(value: str) -> str:
    """Mark a secret."""
    return value


def store(*, algorithm: Algorithm) -> int:
    """Store data.

    Mark each secret with `secret`.

    @param algorithm The `Algorithm`; refuses with `UnsafeOutput`.

    @throws MissingSecret A secret is a placeholder.
    """
    return 0
''',
        encoding="utf-8",
    )
    graph = cpdocs.languages.python.extract.build_python_graph(
        project_root=tmp_path, package_root=package, package="vault", version="main"
    )
    site = tmp_path / "site"
    cpdocs.rendering.html.render_html_site(graph, output_directory=site, project_docs_url="../", copyright_text="c")
    store = graph.entities[cpdocs.model.stable_entity_id("python", "function", "vault.store")]
    document = cpdocs.rendering.html._output_file(cpdocs.rendering.common.entity_document(store))
    page = (site / document).read_text(encoding="utf-8")
    card = page[page.index('class="api-signature-card"') :]
    # A Python enum is a type, so the declaration links it like a class.
    signature = card[: card.index("</pre>")]
    assert re.search(r'<a class="cpdocs-api-signature-type" href="[^"]*enum-algorithm[^"]*">', signature)
    # The exception named by @throws is a linked term of a list, apart from its description.
    assert re.search(r'Throws</p><dl><dt><a href="[^"]+"><code>MissingSecret</code></a></dt><dd>A secret', card)
    # Code spans naming API entities link to them; parameter names do not.
    assert re.search(r'<a href="[^"]+"><code>secret</code></a>', card)
    assert re.search(r'<a href="[^"]+"><code>UnsafeOutput</code></a>', card)
    assert "<dt><code>algorithm</code></dt>" in card


@pytest.mark.parametrize(
    ("documentation", "parameters", "returns"),
    [
        ("Add.\n\n@param a One.\n\n@param b Two.\n\n@return Sum.", ["a", "b"], "Sum."),
        ("Add.\n\n@param a One.\n@param b Two.\n@return Sum.", ["a", "b"], "Sum."),
        ("Add.\n@param a One.\n@return Sum.", ["a"], "Sum."),
        ("Add.\n\n@param a One\n    wrapped.\n@returns Sum\n    wrapped.", ["a"], "Sum wrapped."),
        ("Add.\n\n    @param a One.\n    @param b Two.", ["a", "b"], None),
    ],
)
def test_a_field_starts_at_its_line(documentation: str, parameters: list[str], returns: str | None) -> None:
    rendered = cpdocs.rendering.html._documentation_description(documentation)

    assert re.findall(r"<dt><code>(.*?)</code></dt>", rendered) == parameters
    assert "<p>Add.</p>" in rendered
    assert "@" not in re.sub(r"<[^>]+>", "", rendered)
    assert (f"Returns</p><p>{returns}</p>" in rendered) == (returns is not None)


def test_a_wrapped_field_keeps_its_description() -> None:
    rendered = cpdocs.rendering.html._documentation_description("@param a One\n    two.\n@param b Three.")

    assert "<dd>One two.</dd>" in rendered
    assert "<dd>Three.</dd>" in rendered


def test_a_field_named_in_a_sentence_stays_prose() -> None:
    rendered = cpdocs.rendering.html._documentation_description("Write @param and @return\nin a sentence.")

    assert rendered == "<p>Write @param and @return in a sentence.</p>"


def test_cpp_comments_keep_code_blocks(tmp_path: pathlib.Path) -> None:
    clang = shutil.which("clang++") or shutil.which("clang")
    if clang is None:
        pytest.skip("Clang is required for the semantic API backend")

    include = tmp_path / "include"
    include.mkdir()
    (include / "demo.hpp").write_text(
        """namespace demo {
/// Run it,
/// wrapped.
/// ```cpp
/// std::vector<int> v;
///
///
/// if (v.empty()) {
///     run(v);
/// }
/// ```
/// After
/// the block.
///
/// @param value Input.
void fenced(int value);

/// Run it.
///
/// # Notes
/// Values:
/// - one,
///   wrapped
///   1. nested<int>
/// - two
///
/// Plain
/// prose.
void listed();

/// Run it.
///
/// @code
/// if (x) {
///     y<int>();
/// }
/// @endcode
void doxygen();
}
""",
        encoding="utf-8",
    )
    graph = cpdocs.languages.cpp.extract.extract_clang_graph(
        project="demo",
        version="main",
        project_root=tmp_path,
        language="cpp",
        api_roots=[include],
        parse=cpdocs.contract.ParseOptions(
            standard="c++20", include=(), system_include=(), define=(), flags=(), compile_database=None
        ),
        feature_set="default",
        clang_executable=clang,
        work_directory=tmp_path / "work",
    )

    fenced = graph.entities[cpdocs.model.stable_entity_id("cpp", "function", "demo::fenced")].documentation
    assert fenced == (
        "Run it, wrapped.\n\n"
        "```cpp\nstd::vector<int> v;\n\n\nif (v.empty()) {\n    run(v);\n}\n```\n\n"
        "After the block.\n\n@param value Input."
    )
    listed = graph.entities[cpdocs.model.stable_entity_id("cpp", "function", "demo::listed")].documentation
    assert listed == "Run it.\n\n# Notes\nValues:\n- one,\n  wrapped\n  1. nested<int>\n- two\n\nPlain prose."
    assert cpdocs.rendering.html._documentation_description(listed, language="cpp") == (
        "<p>Run it.</p>"
        '<p class="api-doc-heading api-doc-heading-1" role="heading" aria-level="4">Notes</p>'
        "<p>Values:</p>"
        '<ul class="api-doc-list"><li>one, wrapped<ol class="api-doc-list"><li>nested&lt;int&gt;</li></ol></li>'
        "<li>two</li></ul>"
        "<p>Plain prose.</p>"
    )
    doxygen = graph.entities[cpdocs.model.stable_entity_id("cpp", "function", "demo::doxygen")].documentation
    assert doxygen == "Run it.\n\n~~~~cpp\nif (x) {\n    y<int>();\n}\n~~~~"
    assert _code_blocks(cpdocs.rendering.html._documentation_description(doxygen, language="cpp")) == [
        ("cpp", "if (x) {\n    y<int>();\n}")
    ]


def test_python_docstrings_keep_code_blocks(tmp_path: pathlib.Path) -> None:
    package = tmp_path / "src" / "demo"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(
        'def run():\n    """Run it.\n\n    ```python\n    if a:\n\n        b()\n    ```\n    """\n', encoding="utf-8"
    )
    graph = cpdocs.languages.python.extract.build_python_graph(
        project_root=tmp_path, package_root=package, package="demo", version="main"
    )

    run = next(entity for entity in graph.entities.values() if entity.name == "run")
    rendered = cpdocs.rendering.html._documentation_description(run.documentation, language="python")
    assert _code_blocks(rendered) == [("python", "if a:\n \n    b()")]


def _code_blocks(rendered: str) -> list[tuple[str, str]]:
    """The language and the plain text of every code block in rendered documentation."""

    blocks = re.findall(r'<pre class="api-code"><code class="language-([^"]*)">(.*?)</code></pre>', rendered, re.S)
    return [(language, html.unescape(re.sub(r"<[^>]+>", "", content))) for language, content in blocks]


def test_a_fenced_code_block_keeps_its_lines_and_blank_lines() -> None:
    documentation = "Add.\n\n```cpp\nint a = 1;\n\nif (a < 2) {\n    a += 1;\n}\n```\nAfter."
    rendered = cpdocs.rendering.html._documentation_description(documentation)

    assert _code_blocks(rendered) == [("cpp", "int a = 1;\n \nif (a < 2) {\n    a += 1;\n}")]
    assert rendered.startswith("<p>Add.</p><pre")
    assert rendered.endswith("</pre><p>After.</p>")
    assert "```" not in rendered


@pytest.mark.parametrize(
    ("language", "info", "expected"),
    [
        ("rust", "", "rust"),
        ("rust", "no_run", "rust"),
        ("rust", "rust,should_panic", "rust"),
        ("rust", "text", "text"),
        ("rust", "python", "python"),
        ("cpp", "", "text"),
        ("cpp", "c++", "cpp"),
        ("python", "py", "python"),
        ("python", "console", "text"),
    ],
)
def test_the_info_string_selects_the_language_of_a_code_block(language: str, info: str, expected: str) -> None:
    rendered = cpdocs.rendering.html._documentation_description(f"```{info}\nx\n```", language=language)

    assert _code_blocks(rendered) == [(expected, "x")]


def test_a_rust_example_leaves_out_hidden_lines() -> None:
    documentation = "```\n# use demo::run;\n#\nlet a = run();\n## shown\n#[derive(Debug)]\n```"
    rendered = cpdocs.rendering.html._documentation_description(documentation, language="rust")

    assert _code_blocks(rendered) == [("rust", "let a = run();\n# shown\n#[derive(Debug)]")]


def test_hidden_line_rules_apply_only_to_rust_examples() -> None:
    rendered = cpdocs.rendering.html._documentation_description("```python\n# a comment\n```", language="rust")

    assert _code_blocks(rendered) == [("python", "# a comment")]


def test_a_code_block_is_not_read_as_prose_or_fields() -> None:
    documentation = "```\n@param a `not code` **not strong**\n<script>alert(1)</script>\n```\n@param b Real."
    rendered = cpdocs.rendering.html._documentation_description(documentation)

    assert _code_blocks(rendered) == [("text", "@param a `not code` **not strong**\n<script>alert(1)</script>")]
    assert "<script>" not in rendered
    assert re.findall(r"<dt><code>(.*?)</code></dt>", rendered) == ["b"]


def test_an_indented_or_tilde_fence_and_an_unclosed_fence() -> None:
    indented = cpdocs.rendering.html._documentation_description("Text.\n\n    ~~~py\n    if a:\n        b()\n    ~~~")
    unclosed = cpdocs.rendering.html._documentation_description("Text.\n```\nlast line")
    longer = cpdocs.rendering.html._documentation_description("````\n```\ninner\n```\n````")

    assert _code_blocks(indented) == [("python", "if a:\n    b()")]
    assert _code_blocks(unclosed) == [("text", "last line")]
    assert _code_blocks(longer) == [("text", "```\ninner\n```")]


def test_inline_code_with_three_backticks_stays_prose() -> None:
    rendered = cpdocs.rendering.html._documentation_description("```not a fence``` in a sentence.")

    assert "<pre" not in rendered


def test_headings_are_rendered_without_changing_the_page_outline() -> None:
    rendered = cpdocs.rendering.html._documentation_description("Run it.\n\n# Examples\nText.\n### Deep `x` ###")

    assert rendered == (
        "<p>Run it.</p>"
        '<p class="api-doc-heading api-doc-heading-1" role="heading" aria-level="4">Examples</p>'
        "<p>Text.</p>"
        '<p class="api-doc-heading api-doc-heading-3" role="heading" aria-level="6">Deep <code>x</code></p>'
    )


@pytest.mark.parametrize("line", ["#include <x>", "#[derive(Debug)]", "#", "####### seven"])
def test_a_hash_without_a_title_is_not_a_heading(line: str) -> None:
    assert "api-doc-heading" not in cpdocs.rendering.html._documentation_description(f"Text.\n\n{line}")


def test_bullet_and_numbered_lists() -> None:
    documentation = "Values:\n- one\n  wrapped\n- **two**\n\n- three\n\nAfter.\n\n3. c\n4) d"
    rendered = cpdocs.rendering.html._documentation_description(documentation)

    assert rendered == (
        "<p>Values:</p>"
        '<ul class="api-doc-list"><li>one wrapped</li><li><strong>two</strong></li><li>three</li></ul>'
        "<p>After.</p>"
        '<ol class="api-doc-list" start="3"><li>c</li><li>d</li></ol>'
    )


def test_nested_lists_follow_indentation() -> None:
    documentation = "* a\n  1. a1\n  2. a2\n     - deep\n* b\n+ c"
    rendered = cpdocs.rendering.html._documentation_description(documentation)

    assert rendered == (
        '<ul class="api-doc-list"><li>a'
        '<ol class="api-doc-list"><li>a1</li><li>a2<ul class="api-doc-list"><li>deep</li></ul></li></ol>'
        "</li><li>b</li><li>c</li></ul>"
    )


def test_an_indented_comment_keeps_its_list_flat() -> None:
    rendered = cpdocs.rendering.html._documentation_description("    - a\n    - b\n")

    assert rendered == '<ul class="api-doc-list"><li>a</li><li>b</li></ul>'


def test_a_change_of_list_kind_starts_a_new_list() -> None:
    rendered = cpdocs.rendering.html._documentation_description("- a\n1. b")

    assert rendered == '<ul class="api-doc-list"><li>a</li></ul><ol class="api-doc-list"><li>b</li></ol>'


@pytest.mark.parametrize(
    "documentation",
    [
        "The result is\n2. or more.",
        "A value of\n-1 means none.",
        "**Strong** start.",
        "*emphasis* start.",
        "1.5 is used.",
    ],
)
def test_prose_that_resembles_a_list_stays_prose(documentation: str) -> None:
    assert "api-doc-list" not in cpdocs.rendering.html._documentation_description(documentation)


def test_a_list_ends_at_a_field_and_fields_follow_a_list() -> None:
    rendered = cpdocs.rendering.html._documentation_description("- a\n- b\n@param x One.\n\n# Notes\n- c")

    assert rendered.startswith('<ul class="api-doc-list"><li>a</li><li>b</li></ul><p class="api-doc-heading')
    assert re.findall(r"<dt><code>(.*?)</code></dt>", rendered) == ["x"]
    assert rendered.count("<ul") == 2


def test_a_code_block_between_list_items() -> None:
    rendered = cpdocs.rendering.html._documentation_description("- a\n```\n- not an item\n```\n- b")

    assert rendered.count("<ul") == 2
    assert _code_blocks(rendered) == [("text", "- not an item")]


def test_a_rustdoc_item_link_has_no_brackets() -> None:
    rendered = cpdocs.rendering.html._documentation_description(
        "See [`Generator`], [`a`](https://example.org) and [text]."
    )

    assert rendered == ('<p>See <code>Generator</code>, <a href="https://example.org">`a`</a> and [text].</p>')


def test_consecutive_python_fields_render_like_separate_ones(tmp_path: pathlib.Path) -> None:
    package = tmp_path / "src" / "calc"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(
        '''"""Calc package."""


def add(left: int, right: int) -> int:
    """Add two values.

    @param left Left operand.
    @param right Right operand.
    @return Their sum.
    @throws ValueError The values do not fit.
    """
    return left + right
''',
        encoding="utf-8",
    )
    graph = cpdocs.languages.python.extract.build_python_graph(
        project_root=tmp_path, package_root=package, package="calc", version="main"
    )
    site = tmp_path / "site"
    cpdocs.rendering.html.render_html_site(graph, output_directory=site, project_docs_url="../", copyright_text="c")
    add = graph.entities[cpdocs.model.stable_entity_id("python", "function", "calc.add")]
    document = cpdocs.rendering.html._output_file(cpdocs.rendering.common.entity_document(add))
    page = (site / document).read_text(encoding="utf-8")
    card = page[page.index('class="api-signature-card"') :]

    assert "<dt><code>left</code></dt><dd>Left operand.</dd>" in card
    assert "<dt><code>right</code></dt><dd>Right operand.</dd>" in card
    assert "Returns</p><p>Their sum.</p>" in card
    assert "Throws</p><dl><dt><code>ValueError</code></dt><dd>The values do not fit.</dd>" in card


def test_hidden_python_modules_stay_in_the_file_hierarchy(tmp_path: pathlib.Path) -> None:
    package = tmp_path / "src" / "dice"
    (package / "_impl").mkdir(parents=True)
    (package / "__init__.py").write_text('"""Dice package."""\nfrom ._rng import roll\n', encoding="utf-8")
    (package / "_rng.py").write_text('def roll() -> int:\n    """Roll."""\n', encoding="utf-8")
    (package / "_impl" / "tables.py").write_text("TABLE = 1\n", encoding="utf-8")
    (package / "__pycache__").mkdir()
    (package / "__pycache__" / "cached.py").write_text("", encoding="utf-8")

    graph = cpdocs.languages.python.extract.build_python_graph(
        project_root=tmp_path, package_root=package, package="dice", version="main"
    )
    assert sorted(graph.sources) == ["src/dice/__init__.py", "src/dice/_impl/tables.py", "src/dice/_rng.py"]
    # The modules themselves stay out of the API.
    assert {entity.qualified_name for entity in graph.entities.values()} == {"dice"}

    site = tmp_path / "site"
    cpdocs.rendering.html.render_html_site(graph, output_directory=site, project_docs_url="../", copyright_text="c")
    home = (site / "index.html").read_text(encoding="utf-8")
    hierarchy = home[home.index('id="file-hierarchy"') :]
    for name in ("__init__.py", "_rng.py", "tables.py"):
        assert f">{name}</a>" in hierarchy


def test_rustdoc_backend_normalizes_function_signature(tmp_path: pathlib.Path) -> None:
    rustdoc = tmp_path / "rustdoc.json"
    rustdoc.write_text(
        json.dumps(
            {
                "index": {
                    "0": {
                        "name": "parse",
                        "visibility": "public",
                        "docs": "Parse a value.",
                        "inner": {
                            "function": {
                                "sig": {
                                    "inputs": [
                                        [
                                            "value",
                                            {
                                                "borrowed_ref": {
                                                    "lifetime": None,
                                                    "is_mutable": False,
                                                    "type": {"primitive": "str"},
                                                }
                                            },
                                        ]
                                    ],
                                    "output": {
                                        "resolved_path": {
                                            "name": "Result",
                                            "args": {"angle_bracketed": {"args": [{"type": {"primitive": "u64"}}]}},
                                        }
                                    },
                                },
                                "header": {"is_const": False, "is_async": False, "is_unsafe": False, "abi": "Rust"},
                            }
                        },
                    }
                },
                "paths": {"0": {"path": ["dice", "parse"]}},
            }
        ),
        encoding="utf-8",
    )
    graph = cpdocs.languages.rust.extract.build_rust_graph(rustdoc_json=rustdoc, project="dice", project_root=tmp_path)
    entity = graph.entities[cpdocs.model.stable_entity_id("rust", "function", "dice::parse")]
    assert entity.signatures[0].compact == "(&str)"
    assert entity.signatures[0].returns == "Result<u64>"


def test_renderer_generates_standalone_code_oriented_html_site(tmp_path: pathlib.Path) -> None:
    graph = cpdocs.model.ApiGraph(project="dice", version="main", language="cpp")
    namespace = cpdocs.model.ApiEntity(
        id=cpdocs.model.stable_entity_id("cpp", "namespace", "dice"),
        language="cpp",
        kind="namespace",
        name="dice",
        qualified_name="dice",
        documentation="Dice public API.",
    )
    function = cpdocs.model.ApiEntity(
        id=cpdocs.model.stable_entity_id("cpp", "function", "dice::foo"),
        language="cpp",
        kind="function",
        name="foo",
        qualified_name="dice::foo",
        parent=namespace.id,
        signatures=[
            cpdocs.model.ApiSignature(
                parameters=(cpdocs.model.ApiParameter("value", "int"),),
                returns="void",
                attributes=(cpdocs.model.ApiAttribute(name="nodiscard", spelling="[[nodiscard]]"),),
            ),
            cpdocs.model.ApiSignature(parameters=(cpdocs.model.ApiParameter("value", "float"),), returns="void"),
        ],
        documentation=(
            "Do work. See [testing guide](projectdocs:reference/testing/#fixtures) and "
            "@projectdocs{blog/}.\n\nCPDOCS-API-RELATES-TO: bar"
        ),
        feature_sets=["feature-set-001"],
    )
    nested_namespace = cpdocs.model.ApiEntity(
        id=cpdocs.model.stable_entity_id("cpp", "namespace", "dice::meta"),
        language="cpp",
        kind="namespace",
        name="meta",
        qualified_name="dice::meta",
        parent=namespace.id,
    )
    nested_function = cpdocs.model.ApiEntity(
        id=cpdocs.model.stable_entity_id("cpp", "function", "dice::meta::nested"),
        language="cpp",
        kind="function",
        name="nested",
        qualified_name="dice::meta::nested",
        parent=nested_namespace.id,
        signatures=[cpdocs.model.ApiSignature(returns="void")],
    )
    related = cpdocs.model.ApiEntity(
        id=cpdocs.model.stable_entity_id("cpp", "class", "dice::bar"),
        language="cpp",
        kind="class",
        name="bar",
        qualified_name="dice::bar",
        parent=namespace.id,
    )
    method = cpdocs.model.ApiEntity(
        id=cpdocs.model.stable_entity_id("cpp", "method", "dice::bar::run"),
        language="cpp",
        kind="method",
        name="run",
        qualified_name="dice::bar::run",
        parent=related.id,
        signatures=[cpdocs.model.ApiSignature(parameters=(cpdocs.model.ApiParameter("value", "int"),), returns="void")],
    )
    package_info = cpdocs.model.ApiEntity(
        id=cpdocs.model.stable_entity_id("cpp", "struct", "dice::package_info"),
        language="cpp",
        kind="struct",
        name="package_info",
        qualified_name="dice::package_info",
        parent=namespace.id,
    )
    package = cpdocs.model.ApiEntity(
        id=cpdocs.model.stable_entity_id("cpp", "function", "dice::package"),
        language="cpp",
        kind="function",
        name="package",
        qualified_name="dice::package",
        parent=namespace.id,
        signatures=[cpdocs.model.ApiSignature(returns="package_info")],
    )
    macro = cpdocs.model.ApiEntity(
        id=cpdocs.model.stable_entity_id("cpp", "macro", "DICE_TEST"),
        language="cpp",
        kind="macro",
        name="DICE_TEST",
        qualified_name="DICE_TEST",
    )
    graph.add(namespace)
    graph.add(nested_namespace)
    graph.add(nested_function)
    graph.add(function)
    graph.add(related)
    graph.add(method)
    graph.add(package_info)
    graph.add(package)
    graph.add(macro)
    graph.sources["dice/version.hpp"] = "#pragma once\nnamespace dice { namespace meta {} }\n"
    graph.feature_sets["feature-set-001"] = {"features": ["cpu"], "selection": {"features": ["cpu"]}}
    graph.metadata = {"units": [{"id": "dice", "language": "cpp"}], "generator": "test"}
    graph.rebuild_children()

    site = tmp_path / "site"
    template = tmp_path / "api-docs"
    template.mkdir()
    (template / "index.md").write_text(
        "# API Documentation Home\n\n"
        "Reference for `{{ project }}` {{ version }}. See the "
        "[project blog](projectdocs:blog/).\n",
        encoding="utf-8",
    )
    cpdocs.rendering.html.render_html_site(
        graph,
        output_directory=site,
        project_docs_url="../../../../../",
        copyright_text="Copyright © dice developers",
        introduction_file=template / "index.md",
    )

    def html_page(document: pathlib.Path) -> pathlib.Path:
        if document.name == "index.md":
            return site / document.parent / "index.html"
        return site / document.with_suffix("") / "index.html"

    page = html_page(cpdocs.rendering.common.entity_document(function)).read_text(encoding="utf-8")
    assert '<article class="api-signature-card"' in page
    assert "foo(int)" in page
    assert page.count("nodiscard") >= 2
    assert "<span>nodiscard</span>" in page
    assert "Available in feature sets" in page
    assert "<code>cpu</code>" in page
    assert "<strong>Related:</strong>" in page
    assert "projectdocs:" not in page
    assert "reference/testing/#fixtures" in page
    assert ">blog</a>" in page
    assert 'class="language-cpp"' in page
    assert (site / "_symbols" / "dice" / "foo" / "index.html").is_file()
    class_page = html_page(cpdocs.rendering.common.entity_document(related)).read_text(encoding="utf-8")
    assert '<code class="language-cpp">' in class_page
    assert "Public Functions" in class_page
    assert 'id="member-method-run"' in class_page
    assert not html_page(cpdocs.rendering.common.entity_document(method)).is_file()
    method_alias = (site / "_symbols" / "dice" / "bar" / "run" / "index.html").read_text(encoding="utf-8")
    assert "#member-method-run" in method_alias
    package_page = html_page(cpdocs.rendering.common.entity_document(package)).read_text(encoding="utf-8")
    assert 'class="cpdocs-api-signature-type"' in package_page
    assert "struct-package_info/" in package_page
    namespace_page = html_page(cpdocs.rendering.common.entity_document(namespace)).read_text(encoding="utf-8")
    assert "Namespace dice" in namespace_page
    assert '<section id="members"' in namespace_page
    assert "Public Functions" not in namespace_page
    assert "Defined in" not in namespace_page
    assert ">foo()</a>" in namespace_page
    assert ">nested()</a>" in namespace_page
    assert ">run</a>" not in namespace_page
    nested_namespace_page = html_page(cpdocs.rendering.common.entity_document(nested_namespace)).read_text(
        encoding="utf-8"
    )
    assert "groups the public API declared in this scope" in nested_namespace_page
    source_page = (site / "_sources" / "dice" / "version.hpp" / "index.html").read_text(encoding="utf-8")
    assert 'class="language-cpp"' in source_page
    assert '<span class="tok-' in source_page
    assert "style=" not in source_page
    home_page = (site / "index.html").read_text(encoding="utf-8")
    assert "projectdocs:" not in home_page
    assert 'href="../../../../../blog/"' in home_page
    assert "Reference for <code>dice</code> main." in home_page
    assert "API hierarchy" in home_page
    assert "File Hierarchy" in home_page
    assert "api-legend" in home_page
    assert "DICE_TEST" in home_page
    assert 'title="directory">D</span><span>dice</span>' in home_page
    assert ">version.hpp</a>" in home_page
    assert (site / "macros" / "index.html").is_file()
    feature_sets_page = (site / "feature-sets" / "index.html").read_text(encoding="utf-8")
    assert "Described by" in feature_sets_page
    assert "Feature sets have no names" in feature_sets_page
    assert "cpu" in feature_sets_page
    assert 'class="api-feature-set-table"' in feature_sets_page
    assert '<th scope="row">1</th>' in feature_sets_page
    assert (site / "assets" / "cpdocs-api.css").is_file()
    assert (site / "assets" / "cpdocs-api.js").is_file()
    assert "api-outline-children" in home_page
    assert ">run</a>" not in home_page
    assert home_page.count(">foo()</a>") == 2
    assert page.count('class="api-signature-card"') == 2
    class_toc = class_page.split('<aside class="api-toc">', 1)[1]
    assert "run(int)" in class_toc
    css = (site / "assets" / "cpdocs-api.css").read_text(encoding="utf-8")
    assert "--api-sidebar-default: 20.5rem; --api-toc-default: 24rem;" in css
    assert "width: min(80%, 80rem)" in css
    assert "--api-tree-indent: 2.45rem" in css
    assert '.api-outline-toggle::before { content: "+"' in css
    assert "grid-template-columns: 1.45rem minmax(0, 1fr) auto auto" in css
    assert ".api-outline-language { min-width: 0; justify-self: end; overflow: hidden; }" in css
    assert "text-overflow: ellipsis" in css
    assert '<span class="api-outline-language"><span class="api-language-badge">C++</span></span>' in home_page
    assert "border: 1px solid var(--api-border)" in css
    assert '"dice::foo"' in (site / "symbols.json").read_text(encoding="utf-8")


def test_feature_set_page_shows_opaque_selection(tmp_path: pathlib.Path) -> None:
    graph = cpdocs.model.ApiGraph(project="demo", version="main", language="cpp")
    graph.add(
        cpdocs.model.ApiEntity(
            id=cpdocs.model.stable_entity_id("cpp", "namespace", "demo"),
            language="cpp",
            kind="namespace",
            name="demo",
            qualified_name="demo",
            feature_sets=["feature-set-001", "feature-set-002"],
        )
    )
    graph.feature_sets["feature-set-001"] = {"features": ["base"], "selection": {"features": ["base"]}}
    graph.feature_sets["feature-set-002"] = {"features": ["base", "gpu"], "selection": {"features": ["base", "gpu"]}}
    graph.rebuild_children()
    cpdocs.rendering.html.render_html_site(
        graph, output_directory=tmp_path / "site", project_docs_url="../", copyright_text="c"
    )
    page = (tmp_path / "site" / "feature-sets" / "index.html").read_text(encoding="utf-8")
    assert "Feature Sets" in page
    assert "Feature sets have no names" in page
    assert "<code>base</code> <code>gpu</code>" in page


def test_api_html_uses_packaged_template_and_assets(tmp_path: pathlib.Path) -> None:
    graph = cpdocs.model.ApiGraph(project="demo", version="main", language="cpp")
    site = tmp_path / "site"
    cpdocs.rendering.html.render_html_site(graph, output_directory=site, project_docs_url="../", copyright_text="c")
    page = (site / "index.html").read_text(encoding="utf-8")
    assert page.startswith("<!doctype html>")
    assert "demo API documentation" in page
    assert '<main class="api-main">' in page
    assert "<script>document.documentElement" not in page

    resource_root = cpdocs.resources.resource("api")
    init = page.index('src="assets/cpdocs-api-init.js?v=')
    stylesheet = page.index('href="assets/cpdocs-api.css?v=')
    assert init < stylesheet  # Apply saved theme/width before the stylesheet is painted.
    for name in ("cpdocs-api.css", "cpdocs-api.js", "cpdocs-api-init.js"):
        contents = resource_root.joinpath(name).read_bytes()
        assert (site / "assets" / name).read_bytes() == contents
        digest = hashlib.sha1(contents.strip()).hexdigest()[:10]
        assert re.search(rf"assets/{re.escape(name)}\?v={digest}", page)

    # Redirect markup is a file-backed template too.
    assert resource_root.joinpath("redirect.html").is_file()
    assert (site / "assets" / "cpdocs-api-init.js").is_file()


def test_theme_is_written_into_assets_and_linked_after_the_stylesheet(tmp_path: pathlib.Path) -> None:
    logo = tmp_path / "icon.svg"
    logo.write_text("<svg/>", encoding="utf-8")
    extra = tmp_path / "api.css"
    extra.write_text(".api-brand { font-weight: 700; }\n", encoding="utf-8")
    theme = cpdocs.config.SiteTheme(
        logo=logo,
        favicon=logo,
        stylesheet=extra,
        colors={"light": {"accent": "#266c7c"}, "dark": {"on-accent": "#0d1f24"}},
    )
    graph = cpdocs.model.ApiGraph(project="demo", version="main", language="cpp")
    site = tmp_path / "site"
    cpdocs.rendering.html.render_html_site(
        graph, output_directory=site, project_docs_url="../", copyright_text="c", theme=theme
    )

    stylesheet = (site / "assets" / "cpdocs-theme.css").read_text(encoding="utf-8")
    assert 'html[data-theme="light"] {\n  --api-accent: #266c7c;\n}' in stylesheet
    assert 'html[data-theme="dark"] {\n  --api-on-accent: #0d1f24;\n}' in stylesheet
    # The project's own rules come after the colours, so they can use or override them.
    assert stylesheet.index("--api-on-accent") < stylesheet.index(".api-brand { font-weight")
    assert (site / "assets" / "logo.svg").read_bytes() == logo.read_bytes()
    assert (site / "assets" / "favicon.svg").read_bytes() == logo.read_bytes()

    page = (site / "index.html").read_text(encoding="utf-8")
    assert page.index('href="assets/cpdocs-api.css?v=') < page.index('href="assets/cpdocs-theme.css?v=')
    assert re.search(r'<link rel="icon" href="assets/favicon\.svg\?v=[0-9a-f]{10}">', page)
    assert re.search(
        r'<a class="api-brand" href="[^"]*"><img class="api-brand-logo" '
        r'src="assets/logo\.svg\?v=[0-9a-f]{10}" alt="">demo API documentation</a>',
        page,
    )


def test_theme_links_are_relative_to_nested_pages() -> None:
    theme = cpdocs.rendering.html._ThemeAssets(
        stylesheet=cpdocs.rendering.html._ThemeAsset(name="cpdocs-theme.css", version="0123456789"),
        favicon=cpdocs.rendering.html._ThemeAsset(name="favicon.png", version="abcdefabcd"),
    )
    head = cpdocs.rendering.html._theme_head(pathlib.Path("api/demo/class-widget.md"), theme)
    assert 'href="../../../assets/cpdocs-theme.css?v=0123456789"' in head
    assert 'href="../../../assets/favicon.png?v=abcdefabcd"' in head


def test_site_without_theme_keeps_the_cpdocs_look(tmp_path: pathlib.Path) -> None:
    graph = cpdocs.model.ApiGraph(project="demo", version="main", language="cpp")
    site = tmp_path / "site"
    cpdocs.rendering.html.render_html_site(graph, output_directory=site, project_docs_url="../", copyright_text="c")
    assert sorted(path.name for path in (site / "assets").iterdir()) == [
        "cpdocs-api-init.js",
        "cpdocs-api.css",
        "cpdocs-api.js",
    ]
    page = (site / "index.html").read_text(encoding="utf-8")
    assert "cpdocs-theme.css" not in page
    assert 'rel="icon"' not in page
    assert "api-brand-logo" not in page


def test_namespace_pages_list_their_members_on_this_page(tmp_path: pathlib.Path) -> None:
    graph = cpdocs.model.ApiGraph(project="demo", version="main", language="cpp")
    graph.add(
        cpdocs.model.ApiEntity(
            id="cpp:namespace:demo", language="cpp", kind="namespace", name="demo", qualified_name="demo"
        )
    )
    for name in ("convert", "always"):
        graph.add(
            cpdocs.model.ApiEntity(
                id=f"cpp:function:demo::{name}",
                language="cpp",
                kind="function",
                name=name,
                qualified_name=f"demo::{name}",
                parent="cpp:namespace:demo",
                signatures=[cpdocs.model.ApiSignature(returns="int")],
            )
        )
    graph.rebuild_children()
    cpdocs.rendering.html.render_html_site(
        graph, output_directory=tmp_path / "site", project_docs_url="../", copyright_text="c"
    )
    page = (tmp_path / "site" / "api" / "demo" / "index.html").read_text(encoding="utf-8")
    toc = page[page.index('<aside class="api-toc">') :]
    toc = toc[: toc.index("</aside>")]
    assert toc.index("always()") < toc.index("convert()")
    assert 'href="#member-function-always"' in toc
    assert 'id="member-function-always"' in page
