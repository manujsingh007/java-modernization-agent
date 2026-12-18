"""Build, test, measure. The project's own build is the source of truth for every change."""
from __future__ import annotations

import os
import re
import resource
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

COMPILE_ERROR = re.compile(r"\[ERROR\]\s+(?:/[^\s]*/)?([\w/]+\.java):\[(\d+),(\d+)\]\s*(.*)")


@dataclass
class BuildResult:
    ok: bool
    compiled: bool
    tests: int = 0
    failures: int = 0
    errors: int = 0
    feedback: str = ""  # trimmed compiler/test output for the model
    seconds: float = 0.0
    failed_tests: list[str] = field(default_factory=list)


@dataclass
class BenchResult:
    ms: float | None
    cpu_seconds: float


class MavenVerifier:
    def __init__(self, workspace: Path, timeout: int = 600, offline: bool = False):
        self.workspace = workspace
        self.timeout = timeout
        self.mvn = shutil.which("mvn") or "mvn"
        self.offline = offline

    def _mvn(self, *goals: str) -> subprocess.CompletedProcess:
        cmd = [self.mvn, "-B", "-q", *(["-o"] if self.offline else []), *goals]
        return subprocess.run(cmd, cwd=self.workspace, capture_output=True, text=True, timeout=self.timeout,
                              env={**os.environ, "MAVEN_OPTS": os.environ.get("MAVEN_OPTS", "")})

    @property
    def jacoco_xml(self) -> Path:
        return self.workspace / "target" / "site" / "jacoco" / "jacoco.xml"

    def test(self) -> BuildResult:
        reports = self.workspace / "target" / "surefire-reports"
        if reports.exists():
            shutil.rmtree(reports)
        if self.jacoco_xml.exists():
            self.jacoco_xml.unlink()
        start = time.monotonic()
        try:
            proc = self._mvn("test")
        except subprocess.TimeoutExpired:
            return BuildResult(False, True, feedback=f"Build timed out after {self.timeout}s (infinite loop?).",
                              seconds=self.timeout)
        seconds = time.monotonic() - start
        output = proc.stdout + proc.stderr

        compile_errors = [f"{m.group(1).split('/')[-1]}:{m.group(2)}: {m.group(4).strip()}"
                          for m in COMPILE_ERROR.finditer(output)]
        if compile_errors or "COMPILATION ERROR" in output:
            msg = "Compilation failed:\n" + "\n".join(dict.fromkeys(compile_errors)) if compile_errors else _tail(output)
            return BuildResult(False, False, feedback=_trim(msg), seconds=seconds)

        tests = failures = errors = 0
        failed, details = [], []
        for xml in sorted(reports.glob("TEST-*.xml")) if reports.exists() else []:
            root = ET.parse(xml).getroot()
            tests += int(root.get("tests", 0))
            failures += int(root.get("failures", 0))
            errors += int(root.get("errors", 0))
            for case in root.iter("testcase"):
                for kind in ("failure", "error"):
                    el = case.find(kind)
                    if el is not None:
                        name = f"{case.get('classname', '').split('.')[-1]}.{case.get('name')}"
                        failed.append(name)
                        details.append(f"{name}: {(el.get('message') or el.get('type') or '').strip()[:300]}")
        ok = proc.returncode == 0 and failures == 0 and errors == 0
        feedback = "" if ok else (("Failing tests:\n" + "\n".join(details)) if details else _tail(output))
        return BuildResult(ok, True, tests, failures, errors, _trim(feedback), seconds, failed)

    def compile(self) -> bool:
        return self._mvn("compile").returncode == 0

    def compare_benchmark(self, baseline_classes: Path, main_class: str, args: list[str],
                          rounds: int = 5) -> tuple[BenchResult, BenchResult]:
        """Run the baseline and the modernized build alternately (A B A B ...) so that machine noise
        hits both sides equally. Reports median wall time printed by the benchmark (BENCH_MS=...) and
        median CPU time of the JVM, an energy proxy: on one machine CPU seconds track energy use."""
        current = self.workspace / "target" / "classes"
        samples: dict[str, tuple[list, list]] = {"before": ([], []), "after": ([], [])}
        for _ in range(rounds):
            for label, cp in (("before", baseline_classes), ("after", current)):
                ms, cpu = self._bench_once(cp, main_class, args)
                if ms is not None:
                    samples[label][0].append(ms)
                    samples[label][1].append(cpu)
        return tuple(BenchResult(_median(samples[k][0]), _median(samples[k][1])) for k in ("before", "after"))

    def _bench_once(self, classes: Path, main_class: str, args: list[str]) -> tuple[float | None, float]:
        before = resource.getrusage(resource.RUSAGE_CHILDREN)
        proc = subprocess.run(["java", "-cp", str(classes), main_class, *args], capture_output=True, text=True,
                              timeout=self.timeout)
        after = resource.getrusage(resource.RUSAGE_CHILDREN)
        cpu = (after.ru_utime - before.ru_utime) + (after.ru_stime - before.ru_stime)
        m = re.search(r"BENCH_MS=([\d.]+)", proc.stdout)
        return (float(m.group(1)) if m else None), cpu


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    values = sorted(values)
    return values[len(values) // 2]


def _tail(output: str, n: int = 40) -> str:
    lines = [l for l in output.splitlines() if "Picked up" not in l]
    return "\n".join(lines[-n:])


def _trim(s: str, limit: int = 3000) -> str:
    return s if len(s) <= limit else s[:limit] + "\n... (truncated)"
