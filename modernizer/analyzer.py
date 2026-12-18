"""Static analysis: find legacy patterns, score methods, and build a refactoring plan."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from . import java_parser as jp

GENERIC_TYPES = {
    "List", "ArrayList", "LinkedList", "Map", "HashMap", "TreeMap", "LinkedHashMap", "Set", "HashSet",
    "TreeSet", "Collection", "Iterator", "Enumeration", "Vector", "Hashtable", "Iterable", "Comparator",
}
LEGACY_TYPES = {"Vector", "Hashtable", "Enumeration", "StringTokenizer", "Stack", "StringBuffer"}
WRAPPERS = {"Integer", "Long", "Double", "Float", "Short", "Byte", "Boolean", "Character"}
UNSAFE_SHARED_FORMATS = {"SimpleDateFormat", "DecimalFormat", "NumberFormat", "DateFormat"}
LOOPS = {"for_statement", "enhanced_for_statement", "while_statement", "do_statement"}
NESTING = LOOPS | {"if_statement", "try_statement", "switch_expression", "catch_clause"}
BRANCHES = {"if_statement", "for_statement", "enhanced_for_statement", "while_statement", "do_statement",
            "catch_clause", "ternary_expression", "switch_label"}

# rule id -> (weight, short advice given to the model)
RULES: dict[str, tuple[int, str]] = {
    "raw-type": (2, "Use generics instead of raw collection types; drop the casts that become unnecessary."),
    "legacy-collection": (3, "Replace Vector/Hashtable/Enumeration/StringTokenizer/StringBuffer with modern equivalents."),
    "boxing-constructor": (2, "Replace deprecated wrapper constructors (new Integer(..)) with valueOf or primitives."),
    "string-concat-in-loop": (4, "String concatenation inside a loop is quadratic; use StringBuilder, String.join or a Collector."),
    "manual-resource-close": (3, "Replace try/finally close() with try-with-resources."),
    "nested-loop": (3, "Nested loops over the same data (e.g. a hand-written sort) are O(n^2); prefer library algorithms."),
    "deep-nesting": (2, "Reduce nesting with guard clauses / early returns."),
    "long-method": (1, "Method is long; consider extracting private helpers."),
    "high-complexity": (2, "Cyclomatic complexity is high; simplify control flow (lookup tables, switch, helpers)."),
    "swallowed-exception": (1, "Empty catch block; keep behaviour but make the intent explicit."),
    "shared-format-field": (4, "Static SimpleDateFormat/DecimalFormat is not thread-safe; use java.time DateTimeFormatter or a local instance."),
}


@dataclass
class Finding:
    rule: str
    file: str
    line: int
    member: str  # qualified method, or "<class Name>" for class-level findings
    detail: str

    @property
    def weight(self) -> int:
        return RULES[self.rule][0]


@dataclass
class MethodReport:
    file: str
    method: jp.Method
    findings: list[Finding] = field(default_factory=list)
    complexity: int = 1
    coverage: float | None = None  # line coverage from JaCoCo, None if unknown

    @property
    def score(self) -> float:
        return sum(f.weight for f in self.findings) * (1 + self.complexity / 10)


@dataclass
class Target:
    """One unit of work for the agent: a single method, or a whole class when fields are involved."""
    kind: str  # "method" | "class"
    file: str  # relative to source root
    class_name: str
    method_key: tuple | None  # (name, params) for method targets
    label: str
    findings: list[Finding]
    score: float
    coverage: float | None

    def to_dict(self) -> dict:
        return {
            "kind": self.kind, "file": self.file, "label": self.label, "score": round(self.score, 1),
            "coverage": None if self.coverage is None else round(self.coverage, 2),
            "findings": [f.rule for f in self.findings],
        }


def cyclomatic(node) -> int:
    c = 1
    for n in jp.walk(node):
        if n.type in BRANCHES:
            c += 1
        elif n.type == "binary_expression":
            op = n.child_by_field_name("operator")
            if op is not None and op.type in ("&&", "||"):
                c += 1
    return c


def max_nesting(node, depth: int = 0) -> int:
    best = depth
    for child in node.children:
        d = depth + 1 if child.type in NESTING else depth
        best = max(best, max_nesting(child, d))
    return best


def _type_name(node) -> str:
    if node.type == "type_identifier":
        return jp.text(node)
    if node.type == "scoped_type_identifier":
        return jp.text(node.named_children[-1])
    return ""


def _raw_types(root):
    """Yield (node, name) for collection types used without type arguments."""
    for n in jp.walk(root):
        name = _type_name(n)
        if name in GENERIC_TYPES and n.parent is not None and n.parent.type not in ("generic_type", "scoped_type_identifier"):
            # skip import declarations and static calls like Collections.sort
            if n.parent.type in ("import_declaration", "scoped_identifier"):
                continue
            yield n, name


def _line(node) -> int:
    return node.start_point[0] + 1


def _in_loop(node, stop) -> bool:
    n = node.parent
    while n is not None and n != stop:
        if n.type in LOOPS:
            return True
        n = n.parent
    return False


def analyze_method(file: str, m: jp.Method) -> MethodReport:
    node = m.node
    rep = MethodReport(file=file, method=m, complexity=cyclomatic(node))
    seen: set[tuple[str, int]] = set()

    def add(rule: str, n, detail: str):
        key = (rule, _line(n))
        if key not in seen:
            seen.add(key)
            rep.findings.append(Finding(rule, file, _line(n), m.qualified, detail))

    string_locals = set()
    for n in jp.walk(node):
        if n.type == "local_variable_declaration" and jp.text(n.child_by_field_name("type")) == "String":
            for d in n.named_children:
                if d.type == "variable_declarator":
                    string_locals.add(jp.text(d.child_by_field_name("name")))

    for n, name in _raw_types(node):
        add("raw-type", n, f"raw {name}")
    for n in jp.walk(node):
        name = _type_name(n)
        if name in LEGACY_TYPES:
            add("legacy-collection", n, name)
        if n.type == "object_creation_expression" and _type_name(n.child_by_field_name("type")) in WRAPPERS:
            add("boxing-constructor", n, jp.text(n)[:40])
        if n.type == "assignment_expression" and _in_loop(n, node):
            lhs = jp.text(n.child_by_field_name("left"))
            op = jp.text(n.child_by_field_name("operator"))
            rhs = jp.text(n.child_by_field_name("right"))
            if lhs in string_locals and (op == "+=" or (op == "=" and rhs.replace(" ", "").startswith(lhs + "+"))):
                add("string-concat-in-loop", n, f"{lhs} {op} ...")
        if n.type == "try_statement":
            fin = next((c for c in n.children if c.type == "finally_clause"), None)
            if fin is not None and ".close()" in jp.text(fin):
                add("manual-resource-close", n, "close() in finally")
        if n.type in LOOPS and any(c.type in LOOPS for c in jp.walk(n) if c != n):
            if not _in_loop(n, node):
                add("nested-loop", n, "loop inside loop")
        if n.type == "catch_clause":
            body = n.child_by_field_name("body")
            if body is not None and not [c for c in body.named_children if "comment" not in c.type]:
                add("swallowed-exception", n, "empty catch")

    depth = max_nesting(node)
    if depth >= 4:
        add("deep-nesting", node, f"nesting depth {depth}")
    if m.loc > 30:
        add("long-method", node, f"{m.loc} lines")
    if rep.complexity > 8:
        add("high-complexity", node, f"cyclomatic complexity {rep.complexity}")
    return rep


def analyze_class_level(file: str, source: str) -> list[Finding]:
    tree = jp.parse(source)
    out = []
    for n in jp.walk(tree.root_node):
        if n.type != "field_declaration":
            continue
        cls = jp.enclosing_class(n)
        member = f"<class {cls}>"
        ftype = n.child_by_field_name("type")
        tname = _type_name(ftype) if ftype is not None else ""
        mods = next((c for c in n.children if c.type == "modifiers"), None)
        is_static = mods is not None and "static" in jp.text(mods).split()
        if is_static and tname in UNSAFE_SHARED_FORMATS:
            out.append(Finding("shared-format-field", file, _line(n), member, f"static {tname}"))
        if tname in LEGACY_TYPES:
            out.append(Finding("legacy-collection", file, _line(n), member, f"field of type {tname}"))
        for t, name in _raw_types(n):
            out.append(Finding("raw-type", file, _line(t), member, f"field of raw type {name}"))
    return out


# ---------------------------------------------------------------- coverage

def _line_ratio(element) -> float | None:
    for c in element.findall("counter"):
        if c.get("type") == "LINE":
            missed, covered = int(c.get("missed")), int(c.get("covered"))
            return covered / (missed + covered) if missed + covered else None
    return None


def load_coverage(jacoco_xml: Path) -> dict[str, dict]:
    """class simple name -> {"ratio": class line coverage, "methods": [(name, first line, ratio)]}"""
    cov: dict[str, dict] = {}
    if not jacoco_xml.exists():
        return cov
    root = ET.parse(jacoco_xml).getroot()
    for cls in root.iter("class"):
        simple = cls.get("name", "").split("/")[-1]
        methods = []
        for m in cls.findall("method"):
            ratio = _line_ratio(m)
            if ratio is not None:
                methods.append((m.get("name"), int(m.get("line", "0") or 0), ratio))
        cov[simple] = {"ratio": _line_ratio(cls), "methods": methods}
    return cov


def total_line_coverage(jacoco_xml: Path, exclude_classes: set[str] | None = None) -> float | None:
    """Line coverage over all classes except the excluded ones (e.g. the benchmark driver)."""
    if not jacoco_xml.exists():
        return None
    exclude_classes = exclude_classes or set()
    missed = covered = 0
    for cls in ET.parse(jacoco_xml).getroot().iter("class"):
        if cls.get("name", "").split("/")[-1].split("$")[0] in exclude_classes:
            continue
        for c in cls.findall("counter"):
            if c.get("type") == "LINE":
                missed += int(c.get("missed"))
                covered += int(c.get("covered"))
    return covered / (missed + covered) if missed + covered else None


def _method_coverage(cov, m: jp.Method) -> float | None:
    name = "<init>" if m.node.type == "constructor_declaration" else m.sig.name
    for mname, line, ratio in cov.get(m.class_name, {}).get("methods", []):
        if mname == name and m.start_line <= line <= m.end_line:
            return ratio
    return None


# ---------------------------------------------------------------- whole project

@dataclass
class Analysis:
    methods: list[MethodReport]
    class_findings: dict[str, list[Finding]]  # file -> findings
    sources: dict[str, str]  # file -> source
    class_coverage: dict[str, float | None] = field(default_factory=dict)  # file -> line coverage

    @property
    def findings(self) -> list[Finding]:
        out = [f for fs in self.class_findings.values() for f in fs]
        for r in self.methods:
            out.extend(r.findings)
        return out

    def rule_counts(self) -> Counter:
        return Counter(f.rule for f in self.findings)


def analyze_project(source_root: Path, exclude: list[str] | None = None, jacoco_xml: Path | None = None) -> Analysis:
    exclude = exclude or []
    cov = load_coverage(jacoco_xml) if jacoco_xml else {}
    reports, class_findings, sources, class_cov = [], {}, {}, {}
    for path in sorted(source_root.rglob("*.java")):
        rel = path.relative_to(source_root).as_posix()
        if any(path.name == e or rel == e for e in exclude):
            continue
        source = path.read_text(encoding="utf-8")
        sources[rel] = source
        class_cov[rel] = cov.get(jp.top_level_class(source), {}).get("ratio")
        class_findings[rel] = analyze_class_level(rel, source)
        for m in jp.methods(source):
            r = analyze_method(rel, m)
            r.coverage = _method_coverage(cov, m)
            reports.append(r)
    return Analysis(reports, class_findings, sources, class_cov)


def plan(analysis: Analysis, max_targets: int = 10, max_class_lines: int = 250) -> list[Target]:
    """Rank work. A class with field-level findings becomes one class-wide target (fields and the
    methods that use them must change together); everything else is refactored method by method."""
    targets: list[Target] = []
    by_file: dict[str, list[MethodReport]] = {}
    for r in analysis.methods:
        by_file.setdefault(r.file, []).append(r)

    for file, reps in by_file.items():
        cls_f = analysis.class_findings.get(file, [])
        n_lines = analysis.sources[file].count("\n") + 1
        if cls_f and n_lines <= max_class_lines:
            findings = cls_f + [f for r in reps for f in r.findings]
            score = sum(f.weight for f in cls_f) + sum(r.score for r in reps)
            cls = jp.top_level_class(analysis.sources[file])
            targets.append(Target("class", file, cls, None, f"class {cls}", findings, score,
                                  analysis.class_coverage.get(file)))
        else:
            for r in reps:
                if r.findings:
                    targets.append(Target("method", file, r.method.class_name, r.method.sig.key(),
                                          r.method.qualified, r.findings, r.score, r.coverage))
    targets.sort(key=lambda t: t.score, reverse=True)
    return targets[:max_targets]
