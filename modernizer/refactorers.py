"""Strategies that propose code. The agent treats every strategy the same way: propose, check, verify."""
from __future__ import annotations

import re

from . import prompts
from .analyzer import Finding
from .llm import LLMClient, Usage


class Refactorer:
    name = "base"
    model = ""
    can_write_tests = False

    @property
    def usage(self) -> Usage:
        return Usage()

    def refactor_method(self, file: str, outline: str, method_code: str, findings: list[Finding],
                        feedback: str) -> str:
        raise NotImplementedError

    def refactor_class(self, file: str, source: str, findings: list[Finding], feedback: str) -> str:
        raise NotImplementedError

    def write_tests(self, file: str, source: str, test_class: str, package: str, related: dict[str, str],
                    existing_tests: str, feedback: str) -> str | None:
        return None


class LLMRefactorer(Refactorer):
    can_write_tests = True

    def __init__(self, client: LLMClient):
        self.client = client
        self.name = client.name
        self.model = client.model

    @property
    def usage(self) -> Usage:
        return self.client.usage

    def refactor_method(self, file, outline, method_code, findings, feedback):
        return self.client.complete(prompts.REFACTOR_SYSTEM,
                                    prompts.refactor_method(file, outline, method_code, findings, feedback))

    def refactor_class(self, file, source, findings, feedback):
        return self.client.complete(prompts.REFACTOR_SYSTEM, prompts.refactor_class(file, source, findings, feedback))

    def write_tests(self, file, source, test_class, package, related, existing_tests, feedback):
        return self.client.complete(prompts.TESTGEN_SYSTEM, prompts.write_tests(
            file, source, test_class, package, related, existing_tests, feedback))


class RuleBasedRefactorer(Refactorer):
    """Baseline without a model: the kind of find-and-replace rewrites classic tools do.

    It is fast and free, but it cannot reason about types or control flow, so many of its edits fail
    to compile and are rolled back by the agent. That gap is what the LLM strategies are measured against.
    """
    name = "rules"
    model = "regex rewrites"

    REWRITES = [
        (re.compile(r"\bnew (Integer|Long|Double|Float|Short|Byte|Boolean|Character)\("), r"\1.valueOf("),
        (re.compile(r"\bStringBuffer\b"), "StringBuilder"),
        (re.compile(r"\bVector\b"), "ArrayList"),
        (re.compile(r"\bHashtable\b"), "HashMap"),
        (re.compile(r"\.addElement\("), ".add("),
    ]

    def _rewrite(self, code: str) -> str:
        for pattern, repl in self.REWRITES:
            code = pattern.sub(repl, code)
        return f"```java\n{code}\n```"

    def refactor_method(self, file, outline, method_code, findings, feedback):
        return self._rewrite(method_code)

    def refactor_class(self, file, source, findings, feedback):
        return self._rewrite(source)
