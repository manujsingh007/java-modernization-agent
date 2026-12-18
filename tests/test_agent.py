"""Agent loop tests. The fast ones use a fake build; the integration test runs real Maven."""
import shutil
from pathlib import Path

import pytest

from modernizer.agent import AgentConfig, ModernizationAgent
from modernizer.llm import ScriptedClient
from modernizer.refactorers import LLMRefactorer, RuleBasedRefactorer
from modernizer.verifier import BuildResult

from conftest import FIXTURES, SAMPLE

PKG = "src/main/java/com/example/inventory"


class FakeVerifier:
    """Pretends to build: red if any main source contains the word BROKEN."""

    def __init__(self, workspace: Path, offline: bool = False):
        self.workspace = workspace
        self.jacoco_xml = workspace / "target" / "jacoco.xml"  # never exists -> coverage unknown

    def test(self) -> BuildResult:
        broken = any("BROKEN" in p.read_text() for p in (self.workspace / "src/main/java").rglob("*.java"))
        if broken:
            return BuildResult(False, False, feedback="Compilation failed:\nA.java:3: cannot find symbol BROKEN")
        return BuildResult(True, True, tests=3)

    def compare_benchmark(self, *args, **kwargs):
        raise AssertionError("not used")


def tiny_project(tmp_path: Path) -> Path:
    proj = tmp_path / "proj"
    src = proj / "src/main/java/p"
    src.mkdir(parents=True)
    (src / "A.java").write_text(
        "package p;\n\npublic class A {\n    public String join(java.util.List xs) {\n        String s = \"\";\n"
        "        for (int i = 0; i < xs.size(); i++) {\n            s += xs.get(i);\n        }\n        return s;\n    }\n}\n")
    return proj


GOOD = "```java\npublic String join(java.util.List xs) {\n    StringBuilder sb = new StringBuilder();\n    for (Object x : xs) {\n        sb.append(x);\n    }\n    return sb.toString();\n}\n```"
BROKEN = GOOD.replace("sb.append(x);", "sb.append(BROKEN);")


def cfg(**kw):
    base = dict(max_targets=5, max_attempts=3)
    base.update(kw)
    return AgentConfig(**base)


def run(tmp_path, answers, **kw):
    client = ScriptedClient(answers)
    agent = ModernizationAgent(tiny_project(tmp_path), LLMRefactorer(client), tmp_path / "run",
                               cfg(generate_tests=False, **kw), log=lambda _: None, verifier_factory=FakeVerifier)
    return agent.run(), client


def test_skips_untested_code_when_no_tests_can_be_written(tmp_path):
    result, client = run(tmp_path, [], min_coverage=0.6)
    assert result.outcomes[0].status == "skipped"
    assert "no safety net" in result.outcomes[0].reason
    assert client.usage.calls == 0


def test_accepts_good_proposal_and_commits(tmp_path):
    result, _ = run(tmp_path, [GOOD], min_coverage=0)
    o = result.outcomes[0]
    assert o.status == "accepted" and o.commit
    code = (tmp_path / "run/workspace/src/main/java/p/A.java").read_text()
    assert "StringBuilder" in code
    assert "accepted" in (tmp_path / "run/report.md").read_text()


def test_build_error_is_fed_back_and_repaired(tmp_path):
    result, client = run(tmp_path, [BROKEN, GOOD], min_coverage=0)
    o = result.outcomes[0]
    assert [a.stage for a in o.attempts] == ["compile", "accepted"]
    assert "cannot find symbol BROKEN" in client.prompts[1][1]  # the second prompt carries the error


def test_guardrail_rejection_never_reaches_the_build(tmp_path):
    changed_signature = GOOD.replace("public String join", "public Object join")
    result, client = run(tmp_path, [changed_signature, changed_signature + " ", GOOD], min_coverage=0)
    stages = [a.stage for a in result.outcomes[0].attempts]
    assert stages == ["guardrail", "guardrail", "accepted"]
    assert "Signature changed" in client.prompts[1][1]


def test_gives_up_and_rolls_back(tmp_path):
    result, _ = run(tmp_path, [BROKEN, BROKEN + "\n", BROKEN + "\n\n"], min_coverage=0)
    assert result.outcomes[0].status == "rejected"
    assert "BROKEN" not in (tmp_path / "run/workspace/src/main/java/p/A.java").read_text()
    assert result.final_ok


# ------------------------------------------------------------------ real Maven

needs_maven = pytest.mark.skipif(shutil.which("mvn") is None or shutil.which("java") is None,
                                 reason="Maven and a JDK are required")


def price_project(tmp_path: Path) -> Path:
    proj = tmp_path / "price"
    (proj / PKG).mkdir(parents=True)
    shutil.copy(SAMPLE / "pom.xml", proj / "pom.xml")
    for name in ("Product.java", "PriceCalculator.java"):
        shutil.copy(SAMPLE / PKG / name, proj / PKG / name)
    return proj


@pytest.mark.integration
@needs_maven
def test_end_to_end_with_maven(tmp_path):
    """Untested legacy method -> agent writes characterization tests -> first rewrite breaks a boundary
    case and is caught by those tests -> second rewrite passes and is committed."""
    answers = [(FIXTURES / f).read_text() for f in
               ("price_tests.txt", "price_refactor_buggy.txt", "price_refactor_fixed.txt")]
    client = ScriptedClient(answers)
    agent = ModernizationAgent(price_project(tmp_path), LLMRefactorer(client), tmp_path / "run",
                               AgentConfig(max_targets=1), log=lambda _: None)
    result = agent.run()

    o = result.outcomes[0]
    assert o.tests_generated == 6
    assert [a.stage for a in o.attempts] == ["tests", "accepted"]
    assert "retailTenOrMoreGetsTwoPercent" in o.attempts[0].message
    assert result.final_ok and result.final_tests == 6
    assert result.coverage_after > (result.coverage_before or 0)
    assert result.findings_after.get("deep-nesting", 0) < result.findings_before["deep-nesting"]
    code = (tmp_path / "run/workspace" / PKG / "PriceCalculator.java").read_text()
    assert "private static double wholesaleDiscount" in code


@pytest.mark.integration
@needs_maven
def test_rule_baseline_on_sample_keeps_build_green(tmp_path):
    result = ModernizationAgent(SAMPLE, RuleBasedRefactorer(), tmp_path / "run", log=lambda _: None).run()
    assert result.final_ok
    assert result.baseline_tests == result.final_tests
    assert all(o.status in ("accepted", "rejected", "skipped") for o in result.outcomes)
