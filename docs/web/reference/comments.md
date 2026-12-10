<!--
SPDX-FileCopyrightText: 2026 cpdocs developers
SPDX-License-Identifier: Apache-2.0
-->
# Documentation comments

In C and C++, Clang attaches documentation comments to declarations; cpdocs reads them from the
semantic AST, so a comment belongs to the declaration the compiler parsed.

```cpp
/// Add two values.
///
/// @param left Left operand.
/// @param right Right operand.
/// @return Their sum.
int add(int left, int right);
```

In Python, docstrings document modules, classes and functions; a string literal directly below an
assignment documents the assigned name.

```python
def add(left: int, right: int) -> int:
    """Add two values.

    @param left Left operand.
    @param right Right operand.
    @return Their sum.
    """
```

`@tparam NAME`, `@param NAME`, `@return` and `@throws TYPE` are shown as titled lists below the
description, whatever their order in the comment. A field starts at a line that begins with its
command and runs to the next field or blank line, so it can wrap over several lines, and blank lines
between fields make no difference. A command in the middle of a sentence is ordinary text. The type
named by `@throws` links to its page when it is part of the documented API.

Prose may use inline code, `**strong**` text and Markdown links. Inline code that names an entity of
the documented API, such as `` `Algorithm` `` or `` `secret()` ``, links to it, and so does the
rustdoc form ``[`Algorithm`]``. Links to the project website use `projectdocs:`.

## Blocks

A comment is a sequence of paragraphs, headings, lists and code blocks. The lines of a paragraph are
joined, so a comment can wrap anywhere, and a blank line ends a paragraph.

A line of one to six `#` followed by a title is a heading. Headings are shown inside the description
of the entity and do not enter the outline of the page.

A line that starts with `-`, `*` or `+` and a space is an item of a bullet list, and one that starts
with a number and `.` or `)` is an item of a numbered list. An item runs over the lines that follow
it. An item indented by two or more columns relative to the item before it starts a nested list. A
bullet starts a list anywhere. A number starts a list after a blank line, or directly below a
paragraph when it is 1, so a wrapped line that happens to begin with a number stays prose.

```cpp
/// Solve the system.
///
/// # Requirements
/// - the matrix is square
/// - the matrix is not singular:
///   1. no zero row
///   2. no zero column
void solve(matrix& a);
```

A fenced code block, opened and closed by a line of three or more backticks or tildes, is shown as
code with its lines and blank lines kept. The word after the opening fence names its language: `c`,
`cpp`, `cuda`, `hip`, `fortran`, `python` or `rust`. A block with another word, or with none, is
shown as plain text.

````cpp
/// Add two values.
///
/// ```cpp
/// int three = add(1, 2);
/// ```
int add(int left, int right);
````

In C and C++ comments, the Doxygen commands `@code` … `@endcode` and `@verbatim` … `@endverbatim`
give the same result as a fenced block of C++ and of plain text.

Rust comments follow rustdoc instead: a block without a language, or with only rustdoc attributes
such as `no_run` or `should_panic`, is Rust, and the lines rustdoc hides, those that start with `# `,
are left out.

Other Markdown blocks, such as tables, block quotes and indented code, are not interpreted; their
lines are shown as prose.

The colours of highlighted code follow the colour scheme the reader has chosen.

A comment line of the form

```cpp
// CPDOCS-API-RELATES-TO: acme::other_entity
```

adds a related-entity link to the declaration that follows.
