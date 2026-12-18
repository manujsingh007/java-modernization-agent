"""Thin layer over tree-sitter-java: find methods, read their signatures, splice code.

tree-sitter is used instead of a Java-8-only parser because LLMs happily write modern Java
(var, switch expressions, records, text blocks) and the guardrails must still be able to read it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache

import tree_sitter_java
from tree_sitter import Language, Node, Parser

CALLABLES = ("method_declaration", "constructor_declaration")


@lru_cache(maxsize=1)
def _parser() -> Parser:
    return Parser(Language(tree_sitter_java.language()))


def parse(source: str):
    return _parser().parse(source.encode("utf-8"))


def text(node: Node | None) -> str:
    return node.text.decode("utf-8") if node is not None else ""


def walk(node: Node):
    """Pre-order traversal."""
    stack = [node]
    while stack:
        n = stack.pop()
        yield n
        stack.extend(reversed(n.children))


@dataclass(frozen=True)
class Signature:
    name: str
    params: tuple[str, ...]
    return_type: str  # "" for constructors
    modifiers: frozenset[str]  # visibility, static, synchronized, abstract

    def key(self) -> tuple:
        """Identity of the method, independent of generic type arguments."""
        return (self.name, tuple(erase(p) for p in self.params))

    def erased(self) -> "Signature":
        """Generifying a raw type (List -> List<Product>) keeps the erasure, so it stays binary
        compatible for callers; the guardrails compare erased signatures."""
        return Signature(self.name, tuple(erase(p) for p in self.params), erase(self.return_type), self.modifiers)

    def __str__(self) -> str:
        mods = " ".join(sorted(self.modifiers))
        return f"{mods} {self.return_type} {self.name}({', '.join(self.params)})".strip()


SIGNIFICANT_MODIFIERS = {"public", "protected", "private", "static", "synchronized", "abstract"}


def signature(node: Node) -> Signature:
    mods: set[str] = set()
    for child in node.children:
        if child.type == "modifiers":
            for m in child.children:
                if m.type in SIGNIFICANT_MODIFIERS:
                    mods.add(m.type)
    params = []
    plist = node.child_by_field_name("parameters")
    if plist is not None:
        for p in plist.named_children:
            if p.type in ("formal_parameter", "spread_parameter"):
                t = p.child_by_field_name("type")
                if t is None:  # spread_parameter has no field name for its type
                    t = next(c for c in p.named_children if c.type not in ("modifiers", "variable_declarator"))
                    params.append(_norm(text(t)) + "...")
                else:
                    params.append(_norm(text(t)))
    rtype = _norm(text(node.child_by_field_name("type"))) if node.type == "method_declaration" else ""
    return Signature(text(node.child_by_field_name("name")), tuple(params), rtype, frozenset(mods))


def erase(type_name: str) -> str:
    out, depth = [], 0
    for ch in type_name:
        if ch == "<":
            depth += 1
        elif ch == ">":
            depth -= 1
        elif depth == 0:
            out.append(ch)
    return "".join(out)


def _norm(s: str) -> str:
    return "".join(s.split())


@dataclass
class Method:
    class_name: str
    node: Node
    sig: Signature
    start_byte: int
    end_byte: int
    start_line: int  # 1-based
    end_line: int
    source: str = field(repr=False)

    @property
    def qualified(self) -> str:
        return f"{self.class_name}.{self.sig.name}({', '.join(self.sig.params)})"

    @property
    def loc(self) -> int:
        return self.end_line - self.start_line + 1


def enclosing_class(node: Node) -> str:
    n = node.parent
    while n is not None:
        if n.type in ("class_declaration", "enum_declaration", "record_declaration", "interface_declaration"):
            return text(n.child_by_field_name("name"))
        n = n.parent
    return ""


def methods(source: str, tree=None) -> list[Method]:
    tree = tree or parse(source)
    out = []
    for n in walk(tree.root_node):
        if n.type in CALLABLES:
            out.append(Method(
                class_name=enclosing_class(n), node=n, sig=signature(n),
                start_byte=n.start_byte, end_byte=n.end_byte,
                start_line=n.start_point[0] + 1, end_line=n.end_point[0] + 1, source=text(n),
            ))
    return out


def top_level_class(source: str) -> str:
    tree = parse(source)
    for n in tree.root_node.named_children:
        if n.type in ("class_declaration", "enum_declaration", "record_declaration", "interface_declaration"):
            return text(n.child_by_field_name("name"))
    return ""


def package_name(source: str) -> str:
    tree = parse(source)
    for n in tree.root_node.named_children:
        if n.type == "package_declaration":
            return text(n.named_children[0])
    return ""


def has_syntax_errors(source: str) -> bool:
    return parse(source).root_node.has_error


def public_api(source: str) -> set[Signature]:
    """Every non-private method/constructor signature of a compilation unit."""
    return {m.sig.erased() for m in methods(source) if "private" not in m.sig.modifiers}


def outline(source: str) -> str:
    """Fields and method signatures of a file: compact context for the model."""
    tree = parse(source)
    lines = []
    for n in walk(tree.root_node):
        if n.type == "package_declaration":
            lines.append(text(n))
        elif n.type in ("class_declaration", "record_declaration", "enum_declaration"):
            lines.append(f"class {text(n.child_by_field_name('name'))}")
        elif n.type == "field_declaration":
            lines.append("  " + " ".join(text(n).split()))
        elif n.type in CALLABLES:
            lines.append(f"  {signature(n)}")
    return "\n".join(lines)


def blank_comments_and_strings(source: str) -> str:
    """Same length as the input, with comments and string literals replaced by spaces.

    Keeps byte offsets stable so regex hits can be mapped back to the original code.
    """
    data = bytearray(source.encode("utf-8"))
    for n in walk(parse(source).root_node):
        if n.type in ("line_comment", "block_comment", "string_literal", "text_block", "character_literal"):
            for i in range(n.start_byte, n.end_byte):
                if data[i] not in (10, 13):
                    data[i] = 32
    return data.decode("utf-8", errors="replace")


def splice(source: str, start_byte: int, end_byte: int, replacement: str) -> str:
    data = source.encode("utf-8")
    return (data[:start_byte] + replacement.encode("utf-8") + data[end_byte:]).decode("utf-8")
