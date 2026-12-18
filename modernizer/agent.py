"""The agent loop: analyse -> plan -> (write safety-net tests) -> propose -> check -> build & test -> keep or roll back."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from . import analyzer, java_parser as jp, patcher
from .refactorers import Refactorer
from .verifier import MavenVerifier, BuildResult

FENCE_FULL = patcher.FENCE


@dataclass
class AgentConfig:
    source_root: str = "src/main/java"
    test_root: str = "src/test/java"
    exclude: list[str] = field(default_factory=list)
    max_targets: int = 8
    max_attempts: int = 3
    max_test_attempts: int = 3
    min_coverage: float = 0.6
    generate_tests: bool = True
    max_class_lines: int = 250
    benchmark_main: str | None = None
    benchmark_args: list[str] = field(default_factory=list)
    offline_build: bool = False

    @classmethod
    def load(cls, project: Path, **overrides) -> "AgentConfig":
        cfg = cls()
        path = project / "modernizer.toml"
        if path.exists():
            data = tomllib.loads(path.read_text())
            for section in ("project", "agent"):
                for k, v in data.get(section, {}).items():
                    if hasattr(cfg, k):
                        setattr(cfg, k, v)
            bench = data.get("benchmark", {})
            cfg.benchmark_main = bench.get("main_class", cfg.benchmark_main)
            cfg.benchmark_args = [str(a) for a in bench.get("args", cfg.benchmark_args)]
        for k, v in overrides.items():
            if v is not None:
                setattr(cfg, k, v)
        return cfg


@dataclass
class Attempt:
    stage: str  # "guardrail" | "compile" | "tests" | "accepted"
    message: str
    build_seconds: float = 0.0


@dataclass
class TargetOutcome:
    label: str
    kind: str
    file: str
    rules: list[str]
    coverage_before: float | None
    status: str = "pending"  # accepted | rejected | skipped
    reason: str = ""
    attempts: list[Attempt] = field(default_factory=list)
    tests_generated: int = 0
    commit: str | None = None


@dataclass
class RunResult:
    project: str
    strategy: str
    model: str
    run_dir: str
    started: str
    seconds: float = 0.0
    baseline_tests: int = 0
    final_tests: int = 0
    coverage_before: float | None = None
    coverage_after: float | None = None
    findings_before: dict = field(default_factory=dict)
    findings_after: dict = field(default_factory=dict)
    bench_ms_before: float | None = None
    bench_ms_after: float | None = None
    cpu_s_before: float | None = None
    cpu_s_after: float | None = None
    build_runs: int = 0
    build_seconds: float = 0.0
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    outcomes: list[TargetOutcome] = field(default_factory=list)
    final_ok: bool = False

    @property
    def accepted(self) -> int:
        return sum(o.status == "accepted" for o in self.outcomes)

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2, default=str)


class Workspace:
    """A disposable copy of the project under git, so every accepted change is a commit and every
    rejected one is a clean rollback."""

    def __init__(self, project: Path, path: Path):
        self.path = path
        if path.exists():
            shutil.rmtree(path)
        shutil.copytree(project, path, ignore=shutil.ignore_patterns("target", ".git", ".idea", "*.class"))
        self.git("init", "-q")
        self.commit("baseline")
        self.git("tag", "baseline")

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", "-c", "user.name=modernizer", "-c", "user.email=modernizer@localhost",
             "-c", "commit.gpgsign=false", *args],
            cwd=self.path, check=True, capture_output=True, text=True).stdout

    def commit(self, message: str) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "--short", "HEAD").strip()

    def diff(self, rev: str = "baseline") -> str:
        return self.git("diff", rev, "HEAD", "--", ".", ":(exclude)target")

    def show(self, rev: str) -> str:
        return self.git("show", "--format=", rev)


class ModernizationAgent:
    def __init__(self, project: Path, refactorer: Refactorer, run_dir: Path, config: AgentConfig | None = None,
                 log: Callable[[str], None] = print, verifier_factory=MavenVerifier):
        self.project = project.resolve()
        self.refactorer = refactorer
        self.run_dir = run_dir
        self.cfg = config or AgentConfig.load(self.project)
        self.log = log
        self.verifier_factory = verifier_factory

    # ---------------------------------------------------------------- helpers
    @property
    def src(self) -> Path:
        return self.ws.path / self.cfg.source_root

    @property
    def tests_dir(self) -> Path:
        return self.ws.path / self.cfg.test_root

    def _build(self) -> BuildResult:
        res = self.verifier.test()
        self.result.build_runs += 1
        self.result.build_seconds += res.seconds
        return res

    def _excluded_classes(self) -> set[str]:
        return {Path(e).stem for e in self.cfg.exclude}

    def _analysis(self, with_coverage: bool = True) -> analyzer.Analysis:
        return analyzer.analyze_project(self.src, self.cfg.exclude,
                                        self.verifier.jacoco_xml if with_coverage else None)

    # ---------------------------------------------------------------- main loop
    def run(self) -> RunResult:
        t0 = time.monotonic()
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.ws = Workspace(self.project, self.run_dir / "workspace")
        self.verifier = self.verifier_factory(self.ws.path, offline=self.cfg.offline_build)
        self.result = RunResult(project=self.project.name, strategy=self.refactorer.name,
                                model=self.refactorer.model, run_dir=str(self.run_dir),
                                started=time.strftime("%Y-%m-%d %H:%M:%S"))

        self.log("Baseline build and tests ...")
        base = self._build()
        if not base.ok:
            raise RuntimeError(f"Baseline build is red; fix the project first.\n{base.feedback}")
        self.result.baseline_tests = base.tests
        self.result.coverage_before = analyzer.total_line_coverage(self.verifier.jacoco_xml, self._excluded_classes())
        if self.result.coverage_before is None and base.tests == 0:
            self.result.coverage_before = 0.0  # no tests at all: JaCoCo writes no report

        analysis = self._analysis()
        self.result.findings_before = dict(analysis.rule_counts())
        targets = analyzer.plan(analysis, self.cfg.max_targets, self.cfg.max_class_lines)
        self.log(f"{len(analysis.findings)} findings, {len(targets)} targets planned.")

        tested_classes: set[str] = set()
        for i, target in enumerate(targets, 1):
            self.log(f"[{i}/{len(targets)}] {target.label} (score {target.score:.1f})")
            outcome = TargetOutcome(target.label, target.kind, target.file, sorted(set(f.rule for f in target.findings)),
                                    target.coverage)
            self.result.outcomes.append(outcome)
            try:
                self._handle_target(target, outcome, tested_classes)
            except Exception as exc:  # a provider outage must not lose the work already done
                outcome.status, outcome.reason = "rejected", f"error: {exc}"
                self.ws.git("checkout", "--", ".")
            self.log(f"    -> {outcome.status}{': ' + outcome.reason if outcome.reason else ''}")

        self.log("Final build and tests ...")
        final = self._build()
        self.result.final_ok = final.ok
        self.result.final_tests = final.tests
        self.result.coverage_after = analyzer.total_line_coverage(self.verifier.jacoco_xml, self._excluded_classes())
        self.result.findings_after = dict(self._analysis(with_coverage=False).rule_counts())
        if self.cfg.benchmark_main and final.ok:
            self.log("Benchmark: baseline vs modernized, interleaved ...")
            baseline_classes = self._baseline_classes()
            if baseline_classes is not None:
                b, a = self.verifier.compare_benchmark(baseline_classes, self.cfg.benchmark_main, self.cfg.benchmark_args)
                self.result.bench_ms_before, self.result.cpu_s_before = b.ms, b.cpu_seconds
                self.result.bench_ms_after, self.result.cpu_s_after = a.ms, a.cpu_seconds

        u = self.refactorer.usage
        self.result.llm_calls, self.result.input_tokens, self.result.output_tokens = u.calls, u.input_tokens, u.output_tokens
        self.result.seconds = time.monotonic() - t0
        (self.run_dir / "modernization.patch").write_text(self.ws.diff())
        (self.run_dir / "results.json").write_text(self.result.to_json())
        from .report import write_report
        write_report(self.result, self.ws, self.run_dir / "report.md")
        return self.result

    def _baseline_classes(self) -> Path | None:
        """Compile the untouched baseline in a separate git worktree."""
        tree = self.run_dir / "baseline"
        if tree.exists():
            shutil.rmtree(tree)
        self.ws.git("worktree", "add", "-q", "--detach", str(tree.resolve()), "baseline")
        ok = self.verifier_factory(tree, offline=self.cfg.offline_build).compile()
        return tree / "target" / "classes" if ok else None

    # ---------------------------------------------------------------- one target
    def _handle_target(self, target: analyzer.Target, outcome: TargetOutcome, tested_classes: set[str]) -> None:
        path = self.src / target.file
        needs_safety_net = self.cfg.min_coverage > 0 and (target.coverage is None or target.coverage < self.cfg.min_coverage)
        if needs_safety_net and target.class_name not in tested_classes:
            if not (self.cfg.generate_tests and self.refactorer.can_write_tests):
                outcome.status = "skipped"
                outcome.reason = (f"coverage {_pct(target.coverage)} is below {_pct(self.cfg.min_coverage)} and this "
                                  "strategy cannot write tests: no safety net")
                return
            added = self._generate_tests(target, path)
            if added == 0:
                outcome.status = "skipped"
                outcome.reason = "could not produce passing characterization tests: no safety net"
                return
            outcome.tests_generated = added
            tested_classes.add(target.class_name)

        feedback, last_answer = "", None
        for attempt in range(1, self.cfg.max_attempts + 1):
            original = path.read_text(encoding="utf-8")
            if target.kind == "method":
                method = next((m for m in jp.methods(original) if m.sig.key() == target.method_key), None)
                if method is None:
                    outcome.status, outcome.reason = "rejected", "method disappeared"
                    return
                findings = analyzer.analyze_method(target.file, method).findings
                if not findings:
                    outcome.status, outcome.reason = "skipped", "no findings left"
                    return
                answer = self.refactorer.refactor_method(target.file, jp.outline(original), method.source,
                                                         findings, feedback)
            else:
                answer = self.refactorer.refactor_class(target.file, original, target.findings, feedback)

            if answer == last_answer:
                outcome.attempts.append(Attempt("guardrail", "strategy repeated a rejected proposal; giving up"))
                break
            last_answer = answer

            try:
                parsed = patcher.parse_answer(answer)
                if target.kind == "method":
                    new_source = patcher.apply_method_patch(original, target.method_key, parsed)
                else:
                    new_source = patcher.apply_class_patch(original, parsed)
                if patcher.same_code(new_source, original):
                    raise patcher.PatchRejected("The proposal does not change the code.")
            except patcher.PatchRejected as exc:
                outcome.attempts.append(Attempt("guardrail", str(exc)))
                feedback = str(exc)
                continue

            path.write_text(new_source, encoding="utf-8")
            res = self._build()
            if res.ok:
                outcome.attempts.append(Attempt("accepted", f"{res.tests} tests passed", res.seconds))
                outcome.status = "accepted"
                outcome.commit = self.ws.commit(f"refactor: {target.label} ({', '.join(outcome.rules)})")
                return
            stage = "compile" if not res.compiled else "tests"
            outcome.attempts.append(Attempt(stage, res.feedback, res.seconds))
            feedback = res.feedback
            path.write_text(original, encoding="utf-8")  # roll back before the next attempt

        outcome.status = "rejected"
        outcome.reason = f"no passing proposal after {len(outcome.attempts)} attempt(s)"
        self._build()  # keep coverage data in sync with the restored code

    def _generate_tests(self, target: analyzer.Target, main_path: Path) -> int:
        source = main_path.read_text(encoding="utf-8")
        package = jp.package_name(source)
        test_class = f"{target.class_name}GeneratedTest"
        test_path = self.tests_dir / Path(target.file).parent / f"{test_class}.java"
        existing_path = self.tests_dir / Path(target.file).parent / f"{target.class_name}Test.java"
        existing = existing_path.read_text(encoding="utf-8") if existing_path.exists() else ""
        related = {}
        for other in sorted(self.src.rglob("*.java")):
            name = other.stem
            if other != main_path and name not in self._excluded_classes() and re.search(rf"\b{name}\b", source):
                related[name] = other.read_text(encoding="utf-8")

        feedback = ""
        for attempt in range(1, self.cfg.max_test_attempts + 1):
            self.log(f"    writing characterization tests for {target.class_name} (attempt {attempt})")
            answer = self.refactorer.write_tests(target.file, source, test_class, package, related, existing, feedback)
            if not answer:
                return 0
            blocks = FENCE_FULL.findall(answer)
            code = max(blocks, key=len) if blocks else answer
            try:
                patcher.check_test_class(code, package, test_class)
            except patcher.PatchRejected as exc:
                feedback = str(exc)
                continue
            test_path.parent.mkdir(parents=True, exist_ok=True)
            test_path.write_text(code, encoding="utf-8")
            res = self._build()
            if res.ok:
                n = sum(1 for line in code.splitlines() if line.strip().startswith("@Test"))
                self.ws.commit(f"test: characterization tests for {target.class_name} ({n} tests)")
                return n
            feedback = res.feedback
            test_path.unlink()
        self._build()
        return 0


def _pct(x: float | None) -> str:
    return "unknown" if x is None else f"{x:.0%}"



