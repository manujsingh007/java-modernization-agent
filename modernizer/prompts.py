"""Prompt templates. Kept in one place so they can be versioned and evaluated like code."""
from __future__ import annotations

from .analyzer import RULES, Finding

REFACTOR_SYSTEM = """You are a senior Java engineer modernizing a legacy codebase.
Rewrite the code you are given so that it is idiomatic, efficient Java 17, and fix the listed findings.

Hard rules:
1. Behaviour must stay exactly the same, including edge cases, ordering, rounding, exceptions and messages.
   Existing unit tests must keep passing without changes.
2. Keep every non-private signature exactly as it is (name, parameter types, return type, modifiers such as
   static and synchronized). Callers depend on them. You may add private helper methods.
3. Use only the JDK. No new libraries.
4. Do not touch code you were not asked to change.

Answer with exactly one ```java code block and nothing else. Put any import statements you need at the top
of the block."""

TESTGEN_SYSTEM = """You are a Java test engineer. Write JUnit 5 characterization tests that pin down the
CURRENT behaviour of a class before it is refactored. The tests must pass against the code exactly as it is
now, including behaviour that looks odd. Cover every branch you can see: boundaries, nulls where the code
handles them, and empty inputs. Use only JUnit 5 (org.junit.jupiter.api) and the JDK. Compare doubles with a
delta. Do not use @Disabled.

Answer with exactly one ```java code block containing the complete test class."""


def _findings_text(findings: list[Finding]) -> str:
    lines, seen = [], set()
    for f in findings:
        lines.append(f"- line {f.line} [{f.rule}] {f.detail}")
        if f.rule not in seen:
            seen.add(f.rule)
    advice = "\n".join(f"- {r}: {RULES[r][1]}" for r in sorted(seen))
    return "\n".join(lines) + "\n\nGuidance:\n" + advice


def refactor_method(file: str, outline: str, method_code: str, findings: list[Finding], feedback: str) -> str:
    parts = [
        f"File: {file}",
        f"Class outline (for context, do not rewrite):\n```\n{outline}\n```",
        f"Method to rewrite:\n```java\n{method_code}\n```",
        f"Findings:\n{_findings_text(findings)}",
        "Return the complete rewritten method (plus any new private helpers).",
    ]
    if feedback:
        parts.append(f"Your previous attempt was rejected:\n```\n{feedback}\n```\nFix the problem and try again.")
    return "\n\n".join(parts)


def refactor_class(file: str, source: str, findings: list[Finding], feedback: str) -> str:
    parts = [
        f"File: {file}",
        f"Class to rewrite:\n```java\n{source}\n```",
        f"Findings:\n{_findings_text(findings)}",
        "Return the complete rewritten file, including the package declaration and imports.",
    ]
    if feedback:
        parts.append(f"Your previous attempt was rejected:\n```\n{feedback}\n```\nFix the problem and try again.")
    return "\n\n".join(parts)


def write_tests(file: str, source: str, test_class: str, package: str, related: dict[str, str],
                existing_tests: str, feedback: str) -> str:
    parts = [
        f"Class under test ({file}):\n```java\n{source}\n```",
    ]
    for name, src in related.items():
        parts.append(f"Related class {name} (read-only):\n```java\n{src}\n```")
    if existing_tests:
        parts.append(f"Existing tests (do not duplicate):\n```java\n{existing_tests}\n```")
    parts.append(f"Write the test class `{test_class}` in package `{package}`.")
    if feedback:
        parts.append(f"Your previous test class was rejected:\n```\n{feedback}\n```\n"
                     "Fix it. Remember the tests must pass against the CURRENT code; if an expectation was "
                     "wrong, correct the expectation, never the class under test.")
    return "\n\n".join(parts)
