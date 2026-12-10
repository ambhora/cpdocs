# --------------------------------------------------------------------------------------------------
# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 cpdocs developers
# --------------------------------------------------------------------------------------------------
"""Static site resources must remain readable after cpdocs is installed as a package."""

from __future__ import annotations

import ast
import os
import pathlib
import shutil
import subprocess
import sys
import tomllib

import cpdocs.build
import cpdocs.resources


def test_resources_resolve_from_cpdocs_share_not_other_namespaces(tmp_path: pathlib.Path, monkeypatch) -> None:
    """A second ``share`` directory must not shadow cpdocs' resources."""
    foreign_share = tmp_path / "share" / "cpdocs" / "api"
    foreign_share.mkdir(parents=True)
    (foreign_share / "layout.html").write_text("wrong package", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))

    repository = pathlib.Path(__file__).resolve().parents[1]
    path = cpdocs.resources.resource("api", "layout.html")
    assert path == repository / "share" / "cpdocs" / "api" / "layout.html"
    assert "${project}" in path.read_text(encoding="utf-8")


def test_packaged_templates_and_assets_are_files() -> None:
    expected = (
        "layout.html",
        "redirect.html",
        "versions-redirect.html",
        "index.md",
        "namespace-description.html",
        "feature-sets-intro.html",
        "configuration-options-intro.html",
        "cpdocs-api.css",
        "cpdocs-api.js",
        "cpdocs-api-init.js",
    )
    for name in expected:
        assert cpdocs.resources.resource("api", name).is_file(), name
        assert cpdocs.resources.resource("api", name).read_bytes(), name
    assert "API Documentation Home" in cpdocs.resources.shared_text("api/index.md")
    assert "${project}" in cpdocs.resources.shared_text("api/layout.html")
    assert "${qualified_name}" in cpdocs.resources.shared_text("api/namespace-description.html")
    assert "<code>demo</code>" in cpdocs.resources.shared_template("api/namespace-description.html").substitute(
        qualified_name="demo", kind="namespace"
    )


def test_wheel_resource_mapping_and_isolated_loading(tmp_path: pathlib.Path) -> None:
    """A wheel's shared directory remains readable outside the project tree."""
    repository = pathlib.Path(__file__).resolve().parents[1]
    config = tomllib.loads((repository / "pyproject.toml").read_text(encoding="utf-8"))
    mapping = config["tool"]["hatch"]["build"]["targets"]["wheel"]["force-include"]
    assert mapping == {"share": "share"}

    # Reproduce the layout installed by the wheel without importing from
    # this source checkout or requiring the Hatch build backend in tests.
    site_packages = tmp_path / "site-packages"
    shutil.copytree(repository / "share", site_packages / "share")
    package = site_packages / "cpdocs"
    package.mkdir(parents=True)
    shutil.copy2(repository / "src" / "cpdocs" / "__init__.py", package / "__init__.py")
    shutil.copy2(repository / "src" / "cpdocs" / "resources.py", package / "resources.py")

    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from cpdocs.resources import resource, shared_text; "
            "assert resource('api', 'cpdocs-api.css').is_file(); "
            "assert 'API Documentation Home' in shared_text('api/index.md')",
        ],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(site_packages)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_source_only_resource_lookup_from_elsewhere(tmp_path: pathlib.Path) -> None:
    """A dev program using only PYTHONPATH=src can still find root-level share."""
    repository = pathlib.Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from cpdocs.resources import shared_text; assert 'API Documentation Home' in shared_text('api/index.md')",
        ],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(repository / "src")},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_version_redirect_uses_a_shared_template_and_escapes_html() -> None:
    text = cpdocs.build._redirect_page("v1.2/")
    assert 'href="v1.2/"' in text
    assert 'content="0; url=v1.2/"' in text
    assert 'href="&quot;&gt;&lt;script&gt;"' in cpdocs.build._redirect_page('"><script>')


def test_runtime_code_does_not_embed_large_static_strings() -> None:
    """Keep substantial resources in share; Python docstrings remain part of the API."""
    source_root = pathlib.Path(__file__).resolve().parents[1] / "src" / "cpdocs"
    for filename in source_root.rglob("*.py"):
        tree = ast.parse(filename.read_text(encoding="utf-8"))
        docstrings = {
            id(node.body[0].value)
            for node in ast.walk(tree)
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and node.body
            and isinstance(node.body[0], ast.Expr)
            and isinstance(node.body[0].value, ast.Constant)
            and isinstance(node.body[0].value.value, str)
        }
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
                assert len(node.value) < 250, (
                    f"{filename.relative_to(source_root)}:{node.lineno}: move substantial static content to share/"
                )


def test_stylesheet_holds_the_generated_syntax_rules() -> None:
    """Highlighted tokens carry classes; the stylesheet must colour them for both schemes."""
    import syntax_css

    import cpdocs.rendering.common

    stylesheet = syntax_css.STYLESHEET.read_text(encoding="utf-8")
    assert syntax_css.current(stylesheet) == syntax_css.generate()
    assert cpdocs.rendering.common._SYNTAX_STYLES == (syntax_css.LIGHT_STYLE, syntax_css.DARK_STYLE)
    assert cpdocs.rendering.common._styled_token_classes() == syntax_css.styled_classes()
    assert 'html[data-theme="dark"] .tok-k' in stylesheet
