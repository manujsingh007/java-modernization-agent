"""Turn a model answer into a file edit, and refuse edits that break the rules before any build runs."""
from __future__ import annotations

import re
from dataclasses import dataclass

from . import java_parser as jp

FENCE = re.compile(r"```(?:java)?[ \t]*\n(.*?)```", re.S)
IMPORT_LINE = re.compile(r"^\s*import\s+(static\s+)?[\w.]+(\.\*)?\s*;\s*$")

# simple name -> fully qualified, for imports the model often forgets
KNOWN_IMPORTS = {
    **{n: f"java.util.{n}" for n in (
        "ArrayList", "LinkedList", "List", "Map", "HashMap", "TreeMap", "LinkedHashMap", "Set", "HashSet",
        "TreeSet", "Collection", "Collections", "Comparator", "Iterator", "Objects", "Optional", "Arrays",
        "Locale", "Deque", "ArrayDeque", "EnumMap", "StringJoiner", "Vector", "Hashtable", "Enumeration",
        "StringTokenizer", "Date")},
    **{n: f"java.util.stream.{n}" for n in ("Collectors", "Stream", "IntStream")},
    **{n: f"java.util.concurrent.{n}" for n in ("ConcurrentHashMap",)},
    **{n: f"java.time.{n}" for n in ("LocalDate", "LocalDateTime", "ZoneId", "Instant")},
    "DateTimeFormatter": "java.time.format.DateTimeFormatter",
    "SimpleDateFormat": "java.text.SimpleDateFormat",
    "BufferedReader": "java.io.BufferedReader",
    "IOException": "java.io.IOException",
    "Reader": "java.io.Reader",
    "UncheckedIOException": "java.io.UncheckedIOException",
}
ALLOWED_IMPORT_PREFIXES = ("java.", "javax.", "org.junit.")


class PatchRejected(Exception):
    """A proposal that is refused by a guardrail; the message is fed back to the model."""


@dataclass
class ParsedAnswer:
    code: str
    imports: list[str]


def parse_answer(raw: str) -> ParsedAnswer:
    blocks = FENCE.findall(raw)
    if blocks:
        code = max(blocks, key=len)  # the code block, not a stray one-liner
    elif "{" in raw:
        code = raw
    else:
        raise PatchRejected("The answer contained no Java code block.")
    imports, body = [], []
    for line in code.strip("\n").splitlines():
        if not body and (IMPORT_LINE.match(line) or not line.strip()):
            if line.strip():
                imports.append(line.strip())
            continue
        body.append(line)
    return ParsedAnswer("\n".join(body).rstrip() + "\n", imports)


def _strip_leading_comments(code: str) -> str:
    code = code.lstrip()
    while True:
        if code.startswith("/*"):
            end = code.find("*/")
            if end < 0:
                return code
            code = code[end + 2:].lstrip()
        elif code.startswith("//"):
            code = code.split("\n", 1)[1].lstrip() if "\n" in code else ""
        else:
            return code


def _indent_of(line: str) -> int:
    return len(line) - len(line.lstrip(" \t"))


def _reindent(code: str, indent: str) -> str:
    """Re-indent a method so its body sits at `indent`. The closing brace gives the base indentation,
    which works both for code cut out of a file (first line unindented) and for model output."""
    lines = code.expandtabs(4).strip("\n").splitlines()
    base = _indent_of(next(l for l in reversed(lines) if l.strip()))
    out = [lines[0].strip()]
    for line in lines[1:]:
        if not line.strip():
            out.append("")
        else:
            out.append(indent + line[min(base, _indent_of(line)):].rstrip())
    return "\n".join(out)


def same_code(a: str, b: str) -> bool:
    return " ".join(a.split()) == " ".join(b.split())


def _check_imports(imports: list[str]) -> None:
    for imp in imports:
        name = imp.removeprefix("import").strip().removeprefix("static").strip()
        if not name.startswith(ALLOWED_IMPORT_PREFIXES):
            raise PatchRejected(f"Import '{name}' is not allowed: only the JDK may be used, no new dependencies.")


def _imported_names(source: str) -> tuple[set[str], set[str]]:
    singles, wildcards = set(), set()
    for line in source.splitlines():
        m = re.match(r"\s*import\s+([\w.]+?)(\.\*)?\s*;", line)
        if m:
            (wildcards if m.group(2) else singles).add(m.group(1))
    return singles, wildcards


def fix_imports(source: str, extra: list[str]) -> str:
    """Add the model's imports plus any known JDK type now used but not imported; drop unused
    single-type java.* imports (e.g. Vector after it was replaced)."""
    _check_imports(extra)
    singles, wildcards = _imported_names(source)
    pkg = jp.package_name(source)
    code_only = jp.blank_comments_and_strings(source)
    body_wo_imports = "\n".join(l for l in code_only.splitlines() if not l.lstrip().startswith(("import ", "package ")))
    used = set(re.findall(r"\b([A-Z]\w*)\b", body_wo_imports))

    wanted = []
    for imp in extra:
        fq = imp.removeprefix("import").strip().rstrip(";").strip()
        if fq not in singles and not fq.startswith("static "):
            wanted.append(fq)
    for name in sorted(used):
        fq = KNOWN_IMPORTS.get(name)
        if fq and fq not in singles and fq.rsplit(".", 1)[0] not in wildcards and fq.rsplit(".", 1)[0] != pkg:
            wanted.append(fq)

    lines = source.splitlines()
    kept = []
    for line in lines:
        m = re.match(r"\s*import\s+(java\.[\w.]+)\s*;", line)
        if m and m.group(1).rsplit(".", 1)[1] not in used:
            continue
        kept.append(line)
    new_imports = [f"import {fq};" for fq in dict.fromkeys(wanted)]
    if new_imports:
        idx = max((i for i, l in enumerate(kept) if l.startswith("import ")), default=None)
        if idx is None:
            idx = next((i for i, l in enumerate(kept) if l.startswith("package ")), -1)
            new_imports = [""] + new_imports if idx >= 0 else new_imports
        kept[idx + 1:idx + 1] = new_imports
    # keep import block sorted for a clean diff
    start = next((i for i, l in enumerate(kept) if l.startswith("import ")), None)
    if start is not None:
        end = start
        while end < len(kept) and (kept[end].startswith("import ") or not kept[end].strip()) and end - start < 200:
            end += 1
        while end > start and not kept[end - 1].strip():
            end -= 1
        block = sorted(set(l for l in kept[start:end] if l.strip()))
        kept[start:end] = block
    return "\n".join(kept) + ("\n" if source.endswith("\n") else "")


def apply_method_patch(source: str, method_key: tuple, answer: ParsedAnswer) -> str:
    """Replace one method. The model may add new *private* helper methods next to it."""
    target = next((m for m in jp.methods(source) if m.sig.key() == method_key), None)
    if target is None:
        raise PatchRejected(f"Method {method_key[0]} not found in the current file.")
    code = _strip_leading_comments(answer.code)
    wrapper = f"class __Wrapper__ {{\n{code}\n}}\n"
    if jp.has_syntax_errors(wrapper):
        raise PatchRejected("The rewritten method does not parse as Java (syntax error).")
    new_methods = [m for m in jp.methods(wrapper) if m.class_name == "__Wrapper__"]
    main = [m for m in new_methods if m.sig.key() == method_key]
    if len(main) != 1:
        raise PatchRejected(
            f"Expected exactly one method with signature {target.sig}; keep the name and parameter types unchanged.")
    if main[0].sig.erased() != target.sig.erased():
        raise PatchRejected(f"Signature changed from '{target.sig}' to '{main[0].sig}'. Keep return type and modifiers.")
    existing = {m.sig.key() for m in jp.methods(source)}
    for helper in new_methods:
        if helper is main[0]:
            continue
        if "private" not in helper.sig.modifiers:
            raise PatchRejected(f"New helper {helper.sig.name} must be private.")
        if helper.sig.key() in existing:
            raise PatchRejected(f"Helper {helper.sig.name} clashes with an existing method.")
    if code.count("\n") > 3 * target.loc + 20:
        raise PatchRejected("The rewrite is much longer than the original; keep the change focused.")

    line_start = source.encode("utf-8").rfind(b"\n", 0, target.start_byte) + 1
    indent = source.encode("utf-8")[line_start:target.start_byte].decode("utf-8")
    new_source = jp.splice(source, target.start_byte, target.end_byte, _reindent(code, indent))
    new_source = fix_imports(new_source, answer.imports)
    if jp.has_syntax_errors(new_source):
        raise PatchRejected("The file no longer parses after inserting the rewrite.")
    return new_source


def apply_class_patch(source: str, answer: ParsedAnswer) -> str:
    """Replace a whole compilation unit; package, class name and the non-private API must stay."""
    new_source = answer.code
    if not new_source.lstrip().startswith("package") and jp.package_name(source):
        new_source = f"package {jp.package_name(source)};\n\n" + "\n".join(answer.imports) + "\n\n" + new_source
        answer = ParsedAnswer(new_source, [])
    if jp.has_syntax_errors(new_source):
        raise PatchRejected("The rewritten class does not parse as Java (syntax error).")
    if jp.package_name(new_source) != jp.package_name(source):
        raise PatchRejected("The package declaration changed.")
    if jp.top_level_class(new_source) != jp.top_level_class(source):
        raise PatchRejected("The class name changed.")
    old_api, new_api = jp.public_api(source), jp.public_api(new_source)
    if old_api - new_api:
        missing = ", ".join(sorted(str(s) for s in old_api - new_api))
        raise PatchRejected(f"Public API changed. Missing or altered: {missing}. Callers and tests depend on it.")
    if new_api - old_api:
        added = ", ".join(sorted(str(s) for s in new_api - old_api))
        raise PatchRejected(f"New non-private methods are not allowed: {added}. Make helpers private.")
    if new_source.count("\n") > 3 * source.count("\n") + 20:
        raise PatchRejected("The rewrite is much longer than the original; keep the change focused.")
    return fix_imports(new_source, answer.imports)


def check_test_class(code: str, package: str, class_name: str) -> str:
    if jp.has_syntax_errors(code):
        raise PatchRejected("The test class does not parse as Java (syntax error).")
    if jp.package_name(code) != package:
        raise PatchRejected(f"The test class must be in package {package}.")
    if jp.top_level_class(code) != class_name:
        raise PatchRejected(f"The test class must be named {class_name}.")
    if "@Test" not in code:
        raise PatchRejected("The test class contains no @Test methods.")
    if "@Disabled" in code:
        raise PatchRejected("Disabled tests are not allowed.")
    _check_imports([l for l in code.splitlines() if IMPORT_LINE.match(l)])
    return code
