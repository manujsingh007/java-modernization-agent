"""Command line: analyze | run | eval."""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from . import analyzer
from .agent import AgentConfig, ModernizationAgent
from .evaluate import compare
from .llm import GeminiClient, OpenAICompatibleClient
from .refactorers import LLMRefactorer, RuleBasedRefactorer


def make_strategy(spec: str, base_url: str | None = None):
    """'rules' | 'gemini[:model]' | 'openai[:model]' | 'ollama[:model]'"""
    kind, _, model = spec.partition(":")
    if kind == "rules":
        return RuleBasedRefactorer()
    if kind == "gemini":
        return LLMRefactorer(GeminiClient(model or "gemini-2.5-flash"))
    if kind == "openai":
        return LLMRefactorer(OpenAICompatibleClient(model or "gpt-4.1-mini", base_url=base_url))
    if kind == "ollama":
        client = OpenAICompatibleClient(model or "qwen2.5-coder:7b", base_url=base_url or "http://localhost:11434/v1")
        client.name = "ollama"
        return LLMRefactorer(client)
    raise SystemExit(f"unknown strategy '{spec}' (use rules, gemini[:model], openai[:model], ollama[:model])")


def cmd_analyze(args) -> int:
    project = Path(args.project)
    cfg = AgentConfig.load(project)
    jacoco = project / "target" / "site" / "jacoco" / "jacoco.xml"
    an = analyzer.analyze_project(project / cfg.source_root, cfg.exclude, jacoco if jacoco.exists() else None)
    counts = an.rule_counts()
    print(f"{sum(counts.values())} findings in {len(an.sources)} files")
    for rule, n in counts.most_common():
        print(f"  {n:3d}  {rule}")
    print("\nPlan:")
    for i, t in enumerate(analyzer.plan(an, cfg.max_targets, cfg.max_class_lines), 1):
        cov = "?" if t.coverage is None else f"{t.coverage:.0%}"
        print(f"  {i}. [{t.kind}] {t.label}  score={t.score:.1f}  coverage={cov}  "
              f"rules={', '.join(sorted(set(f.rule for f in t.findings)))}")
    if not jacoco.exists():
        print("\n(no JaCoCo report found: run `mvn test` in the project to see coverage)")
    return 0


def _overrides(args) -> dict:
    return {"max_targets": args.max_targets, "max_attempts": args.max_attempts,
            "generate_tests": False if args.no_test_generation else None}


def cmd_run(args) -> int:
    project = Path(args.project)
    cfg = AgentConfig.load(project, **_overrides(args))
    strategy = make_strategy(args.strategy, args.base_url)
    run_dir = Path(args.out) / f"{time.strftime('%Y%m%d-%H%M%S')}-{strategy.name}"
    result = ModernizationAgent(project, strategy, run_dir, cfg).run()
    print(f"\n{result.accepted}/{len(result.outcomes)} targets accepted. Report: {run_dir / 'report.md'}")
    return 0 if result.final_ok else 1


def cmd_eval(args) -> int:
    project = Path(args.project)
    cfg = AgentConfig.load(project, **_overrides(args))
    strategies = [(spec.replace(":", "-").replace("/", "-"), (lambda s=spec: make_strategy(s, args.base_url)))
                  for spec in args.strategies.split(",")]
    out = Path(args.out) / f"eval-{time.strftime('%Y%m%d-%H%M%S')}"
    path = compare(project, strategies, out, args.repeats, cfg)
    print(path.read_text())
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="modernizer", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("analyze", help="find legacy patterns and print the refactoring plan")
    a.add_argument("project")
    a.set_defaults(func=cmd_analyze)

    for name, func, help_ in (("run", cmd_run, "modernize a project with one strategy"),
                              ("eval", cmd_eval, "compare strategies on the same project")):
        s = sub.add_parser(name, help=help_)
        s.add_argument("project")
        if name == "run":
            s.add_argument("--strategy", default="gemini", help="rules | gemini[:model] | openai[:model] | ollama[:model]")
        else:
            s.add_argument("--strategies", default="rules,gemini", help="comma separated, e.g. rules,gemini,ollama:llama3.1")
            s.add_argument("--repeats", type=int, default=1)
        s.add_argument("--base-url", help="OpenAI-compatible endpoint (Ollama, vLLM, LM Studio)")
        s.add_argument("--max-targets", type=int)
        s.add_argument("--max-attempts", type=int)
        s.add_argument("--no-test-generation", action="store_true")
        s.add_argument("--out", default="runs")
        s.set_defaults(func=func)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
