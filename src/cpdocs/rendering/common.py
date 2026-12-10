# --------------------------------------------------------------------------------------------------
# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 cpdocs developers
# --------------------------------------------------------------------------------------------------
"""Shared rendering helpers for cpdocs' code-oriented API layout."""

from __future__ import annotations

import collections.abc
import hashlib
import html
import pathlib
import re

try:
    import pygments
    import pygments.formatters
    import pygments.lexers
    import pygments.styles
    import pygments.token
except ImportError:  # pragma: no cover - optional dependency in some bootstrap environments
    highlight = None
    lex = None
    HtmlFormatter = None
    CppLexer = FortranLexer = PythonLexer = RustLexer = TextLexer = None

import cpdocs.languages
import cpdocs.model


def split_qualified(name: str, separator: str) -> list[str]:
    """Split a qualified name on ``separator`` outside template argument lists."""

    parts: list[str] = []
    depth = 0
    start = 0
    index = 0
    while index < len(name):
        character = name[index]
        if character == "<":
            depth += 1
        elif character == ">":
            depth = max(0, depth - 1)
        elif depth == 0 and name.startswith(separator, index):
            parts.append(name[start:index])
            index += len(separator)
            start = index
            continue
        index += 1
    parts.append(name[start:])
    return [part for part in parts if part]


def _segments(entity: cpdocs.model.ApiEntity) -> list[str]:
    return split_qualified(entity.qualified_name, cpdocs.languages.rendering_for(entity.language).separator)


# Operator names as words, longest spelling first, so that ``operator<<`` is not read as ``<``.
_OPERATOR_WORDS = (
    ("<=>", "spaceship"),
    ("<<=", "shl-assign"),
    (">>=", "shr-assign"),
    ("->*", "arrow-star"),
    ("new[]", "new-array"),
    ("delete[]", "delete-array"),
    ('""', "literal"),
    ("()", "call"),
    ("[]", "subscript"),
    ("->", "arrow"),
    ("<<", "shl"),
    (">>", "shr"),
    ("==", "eq"),
    ("!=", "ne"),
    ("<=", "le"),
    (">=", "ge"),
    ("&&", "and"),
    ("||", "or"),
    ("++", "inc"),
    ("--", "dec"),
    ("+=", "add-assign"),
    ("-=", "sub-assign"),
    ("*=", "mul-assign"),
    ("/=", "div-assign"),
    ("%=", "mod-assign"),
    ("&=", "and-assign"),
    ("|=", "or-assign"),
    ("^=", "xor-assign"),
    ("<", "lt"),
    (">", "gt"),
    ("+", "add"),
    ("-", "sub"),
    ("*", "mul"),
    ("/", "div"),
    ("%", "mod"),
    ("&", "bitand"),
    ("|", "bitor"),
    ("^", "xor"),
    ("~", "compl"),
    ("!", "not"),
    ("=", "assign"),
    (",", "comma"),
)

# Symbols inside template arguments that must stay distinguishable, spelled as words.
_TYPE_WORDS = (("...", " pack "), ("&&", " rref "), ("&", " ref "), ("*", " ptr "), ("[]", " array "))


def _slug(value: str) -> str:
    """A readable URL segment for one name component.

    ``storage_traits<bool>`` becomes ``storage_traits-bool``, ``vec<T, 0>`` becomes ``vec-t-0``
    and ``operator[]`` becomes ``operator-subscript``. Names that still collide after this are told
    apart when a site is rendered, see :func:`assign_documents`.
    """

    text = value.strip()
    operator = re.fullmatch(r"operator\s*(.+)", text)
    if operator is not None:
        tail = operator.group(1).replace(" ", "")
        for spelling, word in _OPERATOR_WORDS:
            if tail == spelling:
                return f"operator-{word}"
    for spelling, word in _TYPE_WORDS:
        text = text.replace(spelling, word)
    cleaned = re.sub(r"[^A-Za-z0-9_]+", "-", text).strip("-").lower()
    return cleaned or "symbol"


# Documents of entities whose readable path collides with another entity's, set per rendered site.
_DOCUMENT_OVERRIDES: dict[str, pathlib.Path] = {}


def assign_documents(entities: collections.abc.Iterable[cpdocs.model.ApiEntity]) -> None:
    """Resolve path collisions between entities before a site is rendered.

    Entities whose readable document path is shared get a short digest of their qualified name
    appended; all other paths stay readable and do not depend on the rest of the API.
    """

    _DOCUMENT_OVERRIDES.clear()
    by_path: dict[pathlib.Path, list[cpdocs.model.ApiEntity]] = {}
    for entity in entities:
        by_path.setdefault(entity_document(entity), []).append(entity)
    for path, values in by_path.items():
        if len(values) < 2:
            continue
        for entity in values:
            key = f"{entity.language}:{entity.kind}:{entity.qualified_name}"
            digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:7]
            if path.name == "index.md":
                _DOCUMENT_OVERRIDES[entity.id] = path.parent.with_name(f"{path.parent.name}-{digest}") / "index.md"
            else:
                _DOCUMENT_OVERRIDES[entity.id] = path.with_name(f"{path.stem}-{digest}.md")


def entity_document(entity: cpdocs.model.ApiEntity) -> pathlib.Path:
    override = _DOCUMENT_OVERRIDES.get(entity.id)
    if override is not None:
        return override
    rendering = cpdocs.languages.rendering_for(entity.language)
    parts = [_slug(part) for part in _segments(entity)]
    if entity.kind in rendering.container_kinds:
        return pathlib.Path("api", *parts, "index.md")
    if entity.kind in rendering.type_page_kinds:
        if len(parts) > 1:
            return pathlib.Path("api", *parts[:-1], f"{entity.kind}-{parts[-1]}", "index.md")
        return pathlib.Path("api", f"{entity.kind}-{parts[0]}", "index.md")
    if len(parts) > 1:
        return pathlib.Path("api", *parts[:-1], f"{entity.kind}-{parts[-1]}.md")
    return pathlib.Path("api", f"{entity.kind}-{parts[0]}.md")


def _source_document(source_path: str) -> pathlib.Path:
    logical = pathlib.Path(source_path)
    return pathlib.Path("_sources", *logical.parent.parts, logical.name + ".md")


def _source_language(source_path: str) -> str:
    return cpdocs.languages.source_language(source_path)


def _pygments_lexer(language: str):
    lexer_map = {
        "c": pygments.lexers.CppLexer,
        "cpp": pygments.lexers.CppLexer,
        "cuda": pygments.lexers.CppLexer,
        "hip": pygments.lexers.CppLexer,
        "fortran": pygments.lexers.FortranLexer,
        "python": pygments.lexers.PythonLexer,
        "rust": pygments.lexers.RustLexer,
    }
    lexer_type = lexer_map.get(language, pygments.lexers.TextLexer)
    return lexer_type() if lexer_type is not None else None


_FALLBACK_KEYWORDS = {
    "cpp": {
        "alignas",
        "alignof",
        "asm",
        "auto",
        "bool",
        "break",
        "case",
        "catch",
        "char",
        "char8_t",
        "char16_t",
        "char32_t",
        "class",
        "concept",
        "const",
        "consteval",
        "constexpr",
        "constinit",
        "const_cast",
        "continue",
        "co_await",
        "co_return",
        "co_yield",
        "decltype",
        "default",
        "delete",
        "do",
        "double",
        "dynamic_cast",
        "else",
        "enum",
        "explicit",
        "export",
        "extern",
        "false",
        "float",
        "for",
        "friend",
        "goto",
        "if",
        "inline",
        "int",
        "long",
        "mutable",
        "namespace",
        "new",
        "noexcept",
        "nullptr",
        "operator",
        "private",
        "protected",
        "public",
        "register",
        "reinterpret_cast",
        "requires",
        "return",
        "short",
        "signed",
        "sizeof",
        "static",
        "static_assert",
        "static_cast",
        "struct",
        "switch",
        "template",
        "this",
        "thread_local",
        "throw",
        "true",
        "try",
        "typedef",
        "typeid",
        "typename",
        "union",
        "unsigned",
        "using",
        "virtual",
        "void",
        "volatile",
        "wchar_t",
        "while",
    },
    "python": {
        "and",
        "as",
        "assert",
        "async",
        "await",
        "break",
        "class",
        "continue",
        "def",
        "del",
        "elif",
        "else",
        "except",
        "False",
        "finally",
        "for",
        "from",
        "global",
        "if",
        "import",
        "in",
        "is",
        "lambda",
        "None",
        "nonlocal",
        "not",
        "or",
        "pass",
        "raise",
        "return",
        "True",
        "try",
        "while",
        "with",
        "yield",
    },
    "rust": {
        "as",
        "async",
        "await",
        "break",
        "const",
        "continue",
        "crate",
        "dyn",
        "else",
        "enum",
        "extern",
        "false",
        "fn",
        "for",
        "if",
        "impl",
        "in",
        "let",
        "loop",
        "match",
        "mod",
        "move",
        "mut",
        "pub",
        "ref",
        "return",
        "self",
        "Self",
        "static",
        "struct",
        "super",
        "trait",
        "true",
        "type",
        "unsafe",
        "use",
        "where",
        "while",
    },
}


_FALLBACK_TOKEN = re.compile(
    r"//[^\n]*|/\*.*?\*/|#[^\n]*|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|"
    r"\b(?:0[xX][0-9A-Fa-f]+|\d+(?:\.\d+)?)\b|\b[A-Za-z_]\w*\b|\s+|.",
    re.DOTALL,
)


def _fallback_lex(code: str, language: str) -> list[tuple[str, str]]:
    """Small built-in highlighter used when Pygments is unavailable at render time."""

    normalized_language = "cpp" if language in {"c", "cuda", "hip"} else language
    keywords = _FALLBACK_KEYWORDS.get(normalized_language, set())
    values: list[tuple[str, str]] = []
    for match in _FALLBACK_TOKEN.finditer(code):
        token = match.group(0)
        if language in {"c", "cpp", "cuda", "hip"} and token.startswith("#"):
            kind = "preprocessor"
        elif token.startswith("//") or token.startswith("/*") or (language == "python" and token.startswith("#")):
            kind = "comment"
        elif token.startswith(('"', "'")):
            kind = "string"
        elif re.fullmatch(r"(?:0[xX][0-9A-Fa-f]+|\d+(?:\.\d+)?)", token):
            kind = "number"
        elif re.fullmatch(r"[A-Za-z_]\w*", token):
            kind = "keyword" if token in keywords else "name"
        else:
            kind = "plain"
        values.append((kind, token))
    return values


def _fallback_token_html(kind: str, value: str) -> str:
    escaped = html.escape(value)
    if kind == "plain" or not value.strip():
        return escaped
    return f'<span class="cpdocs-syntax-{kind}">{escaped}</span>'


def _styled_token_classes() -> frozenset[str]:
    """The short Pygments token names that the stylesheet gives a style in either colour scheme."""

    names: set[str] = set()
    for style_name in _SYNTAX_STYLES:
        style = pygments.styles.get_style_by_name(style_name)
        for token_type, name in pygments.token.STANDARD_TYPES.items():
            token_style = style.style_for_token(token_type)
            if name and any(token_style[key] for key in ("color", "bgcolor", "bold", "italic", "underline")):
                names.add(name)
    return frozenset(names)


# The Pygments styles of the light and the dark scheme; tools/syntax_css.py writes their colours into
# the stylesheet.
_SYNTAX_STYLES = ("friendly", "github-dark")
_STYLED_TOKEN_CLASSES: frozenset[str] | None = None


def _token_class(token_type) -> str:
    """The class of a highlighted token, or "" for a token no scheme styles.

    Colours are not written into the page: a token carries ``tok-`` and the short Pygments name of
    its type, and the stylesheet colours it for the scheme the reader has chosen.
    """

    global _STYLED_TOKEN_CLASSES
    if _STYLED_TOKEN_CLASSES is None:
        _STYLED_TOKEN_CLASSES = _styled_token_classes()
    while token_type not in pygments.token.STANDARD_TYPES:
        token_type = token_type.parent
    name = pygments.token.STANDARD_TYPES[token_type]
    return f"tok-{name}" if name in _STYLED_TOKEN_CLASSES else ""


def _highlight_source_lines(content: str, language: str) -> list[str]:
    if pygments.lex is None or pygments.formatters.HtmlFormatter is None:
        rendered: list[list[str]] = [[]]
        for kind, value in _fallback_lex(content, language):
            parts = value.split("\n")
            for index, part in enumerate(parts):
                if part:
                    rendered[-1].append(_fallback_token_html(kind, part))
                if index + 1 < len(parts):
                    rendered.append([])
        if content.endswith("\n") and rendered and not rendered[-1]:
            rendered.pop()
        return ["".join(parts) or " " for parts in rendered]

    lexer = _pygments_lexer(language)
    if lexer is None:
        return [html.escape(value) or " " for value in content.splitlines()]

    rendered: list[list[str]] = [[]]
    for token_type, value in pygments.lex(content, lexer):
        token_class = _token_class(token_type)
        parts = value.split("\n")
        for index, part in enumerate(parts):
            if part:
                escaped = html.escape(part)
                if token_class:
                    rendered[-1].append(f'<span class="{token_class}">{escaped}</span>')
                else:
                    rendered[-1].append(escaped)
            if index + 1 < len(parts):
                rendered.append([])

    # lex() normally preserves the final newline as an empty logical line. Do not add an extra
    # displayed line for that terminator; line numbers should match the source file exactly.
    if content.endswith("\n") and rendered and not rendered[-1]:
        rendered.pop()
    return ["".join(parts) or " " for parts in rendered]


def _is_container(entity: cpdocs.model.ApiEntity) -> bool:
    return entity.kind in cpdocs.languages.rendering_for(entity.language).container_kinds


def _is_class_like(entity: cpdocs.model.ApiEntity) -> bool:
    return entity.kind in cpdocs.languages.rendering_for(entity.language).class_like_kinds


def _is_type_page(entity: cpdocs.model.ApiEntity) -> bool:
    return entity.kind in cpdocs.languages.rendering_for(entity.language).type_page_kinds


def _is_function(entity: cpdocs.model.ApiEntity) -> bool:
    return entity.kind in cpdocs.languages.rendering_for(entity.language).function_kinds


def _preferred_type_target(
    name: str, entity: cpdocs.model.ApiEntity, graph: cpdocs.model.ApiGraph
) -> cpdocs.model.ApiEntity | None:
    candidates = [
        candidate
        for candidate in graph.entities.values()
        if candidate.kind in cpdocs.languages.rendering_for(candidate.language).type_like_kinds
        and candidate.name == name
    ]
    if not candidates:
        return None
    if entity.parent:
        same_parent = [candidate for candidate in candidates if candidate.parent == entity.parent]
        if len(same_parent) == 1:
            return same_parent[0]
    return candidates[0] if len(candidates) == 1 else None


def _embedded_member_parent(
    entity: cpdocs.model.ApiEntity, graph: cpdocs.model.ApiGraph
) -> cpdocs.model.ApiEntity | None:
    if not entity.parent or entity.parent not in graph.entities:
        return None
    parent = graph.entities[entity.parent]
    return parent if _is_class_like(parent) else None


def _member_anchor(entity: cpdocs.model.ApiEntity) -> str:
    return f"member-{_slug(entity.kind)}-{_slug(entity.name)}"


def _entity_href(document_path: pathlib.Path, entity: cpdocs.model.ApiEntity, graph: cpdocs.model.ApiGraph) -> str:
    parent = _embedded_member_parent(entity, graph)
    if parent is not None:
        return _relative_link(document_path, entity_document(parent)) + f"#{_member_anchor(entity)}"
    return _relative_link(document_path, entity_document(entity))


def _highlight_declaration(
    code: str,
    language: str,
    *,
    entity: cpdocs.model.ApiEntity,
    graph: cpdocs.model.ApiGraph,
    document_path: pathlib.Path,
) -> str:
    """Highlight a declaration and add semantic links to known API types."""

    if pygments.lex is None or pygments.formatters.HtmlFormatter is None:
        values: list[str] = []
        for kind, value in _fallback_lex(code, language):
            token_html = _fallback_token_html(kind, value)
            stripped = value.strip()
            if kind == "name" and stripped:
                target = _preferred_type_target(stripped, entity, graph)
                if target is not None and target.id != entity.id:
                    href = _entity_href(document_path, target, graph)
                    token_html = (
                        f'<a class="cpdocs-api-signature-type" href="{html.escape(href)}">' + token_html + "</a>"
                    )
                elif stripped == entity.name:
                    token_html = f'<span class="cpdocs-api-signature-name">{token_html}</span>'
            values.append(token_html)
        return "".join(values)

    lexer = _pygments_lexer(language)
    if lexer is None:
        return html.escape(code)

    values: list[str] = []
    tokens = list(pygments.lex(code, lexer))
    if tokens and tokens[-1][1] == "\n":
        tokens.pop()
    for token_type, value in tokens:
        if not value:
            continue
        token_class = _token_class(token_type)
        escaped = html.escape(value)
        token_html = f'<span class="{token_class}">{escaped}</span>' if token_class else escaped

        stripped = value.strip()
        if stripped and re.fullmatch(r"[A-Za-z_]\w*", stripped):
            target = _preferred_type_target(stripped, entity, graph)
            if target is not None and target.id != entity.id:
                href = _entity_href(document_path, target, graph)
                token_html = f'<a class="cpdocs-api-signature-type" href="{html.escape(href)}">' + token_html + "</a>"
            elif stripped == entity.name:
                token_html = f'<span class="cpdocs-api-signature-name">{token_html}</span>'
        values.append(token_html)
    return "".join(values)


def _signature_spelling(entity: cpdocs.model.ApiEntity, signature: cpdocs.model.ApiSignature) -> str:
    value = cpdocs.languages.rendering_for(entity.language).signature_spelling(entity, signature)
    return f"{signature.template}\n{value}" if signature.template else value


def _plain_signature_spelling(entity: cpdocs.model.ApiEntity, signature: cpdocs.model.ApiSignature) -> str:
    return cpdocs.languages.rendering_for(entity.language).signature_spelling(entity, signature)


def _entity_declaration(entity: cpdocs.model.ApiEntity) -> str:
    return cpdocs.languages.rendering_for(entity.language).entity_declaration(entity)


def _paragraphs(text: str) -> str:
    if not text.strip():
        return '<p class="cpdocs-api-undocumented">No API documentation has been provided.</p>'
    return "\n".join(
        f"<p>{html.escape(paragraph.strip())}</p>"
        for paragraph in re.split(r"\n\s*\n", text.strip())
        if paragraph.strip()
    )


def _feature_set_anchor(name: str) -> str:
    return "feature-set-" + _slug(name)


def _resolve_related_entity(
    reference: str, entity: cpdocs.model.ApiEntity, graph: cpdocs.model.ApiGraph
) -> cpdocs.model.ApiEntity | None:
    normalized = reference.strip()
    if not normalized:
        return None

    if "::" in normalized or "." in normalized:
        for candidate in graph.entities.values():
            if candidate.qualified_name == normalized or candidate.name == normalized:
                return candidate

    if entity.parent and entity.parent in graph.entities:
        parent = graph.entities[entity.parent]
        for child_id in parent.children:
            child = graph.entities[child_id]
            if child.name == normalized:
                return child

    matches = [candidate for candidate in graph.entities.values() if candidate.name == normalized]
    return matches[0] if len(matches) == 1 else None


def _documentation_blocks(
    entity: cpdocs.model.ApiEntity, graph: cpdocs.model.ApiGraph
) -> tuple[str, list[tuple[str, cpdocs.model.ApiEntity | None]]]:
    related_names = list(entity.related)
    paragraphs: list[str] = []
    for block in re.split(r"\n\s*\n", entity.documentation.strip()):
        paragraph = block.strip()
        if not paragraph:
            continue
        if paragraph.startswith("CPDOCS-API-RELATES-TO:"):
            payload = paragraph.split(":", 1)[1]
            for item in re.split(r"\s*,\s*", payload.strip()):
                if item and item not in related_names:
                    related_names.append(item)
            continue
        paragraphs.append(paragraph)
    text = "\n\n".join(paragraphs)
    related = [(name, _resolve_related_entity(name, entity, graph)) for name in related_names]
    return _paragraphs(text), related


def _feature_set_display_name(name: str) -> str:
    if name.casefold() in {"cpu", "cuda", "hip", "mpi", "sycl"}:
        return name.upper()
    return name


def _member_summary_spelling(entity: cpdocs.model.ApiEntity) -> str:
    return cpdocs.languages.rendering_for(entity.language).member_summary(entity)


def _relative_link(source: pathlib.Path, target: pathlib.Path) -> str:
    import posixpath

    def output_directory(document: pathlib.Path) -> pathlib.Path:
        if document.name == "index.md":
            return document.parent
        return document.with_suffix("")

    source_dir = output_directory(source)
    target_dir = output_directory(target)
    value = posixpath.relpath(target_dir.as_posix(), source_dir.as_posix())
    return "./" if value == "." else value.rstrip("/") + "/"


def _kind_marker(kind: str, language: str) -> str:
    return cpdocs.languages.kind_marker(kind, language)
