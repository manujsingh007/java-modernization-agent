"""Run several strategies on the same project and compare them in one table."""
from __future__ import annotations

import statistics
import time
from pathlib import Path

from .agent import AgentConfig, ModernizationAgent, RunResult
from .refactorers import Refactorer


def _mean(values):
    values = [v for v in values if v is not None]
    return statistics.mean(values) if values else None


def compare(project: Path, strategies: list[tuple[str, callable]], out_dir: Path, repeats: int = 1,
            config: AgentConfig | None = None, log=print) -> Path:
    """strategies: (label, factory) pairs; the factory builds a fresh Refactorer for every run."""
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for label, factory in strategies:
        runs: list[RunResult] = []
        for k in range(repeats):
            log(f"=== {label} run {k + 1}/{repeats}")
            refactorer: Refactorer = factory()
            agent = ModernizationAgent(project, refactorer, out_dir / f"{label}-{k + 1}", config, log=log)
            runs.append(agent.run())
        planned = sum(len(r.outcomes) for r in runs)
        accepted = sum(r.accepted for r in runs)
        attempts = [len(o.attempts) for r in runs for o in r.outcomes if o.status == "accepted"]
        fixed = [1 - sum(r.findings_after.values()) / max(sum(r.findings_before.values()), 1) for r in runs]
        speed = [(r.bench_ms_before - r.bench_ms_after) / r.bench_ms_before
                 for r in runs if r.bench_ms_before and r.bench_ms_after]
        rows.append({
            "strategy": label,
            "model": runs[0].model,
            "runs": repeats,
            "accepted": f"{accepted}/{planned}",
            "acceptance": accepted / planned if planned else 0,
            "attempts_per_accept": _mean(attempts),
            "findings_removed": _mean(fixed),
            "coverage": (_mean([r.coverage_before for r in runs]), _mean([r.coverage_after for r in runs])),
            "speedup": _mean(speed),
            "green": all(r.final_ok for r in runs),
            "tokens": _mean([r.input_tokens + r.output_tokens for r in runs]),
            "minutes": _mean([r.seconds / 60 for r in runs]),
        })

    def f(x, fmt):
        return "n/a" if x is None else fmt.format(x)

    lines = [
        f"# Strategy comparison on {project.name}",
        "",
        f"{time.strftime('%Y-%m-%d %H:%M')}, {repeats} run(s) per strategy. Means over runs.",
        "",
        "| Strategy | Model | Accepted | Acceptance | Attempts/accept | Findings removed | Coverage before -> after | Benchmark faster by | Build green | Tokens/run | Minutes/run |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        cov = f"{f(r['coverage'][0], '{:.0%}')} -> {f(r['coverage'][1], '{:.0%}')}"
        lines.append(
            f"| {r['strategy']} | {r['model']} | {r['accepted']} | {r['acceptance']:.0%} | "
            f"{f(r['attempts_per_accept'], '{:.1f}')} | {f(r['findings_removed'], '{:.0%}')} | {cov} | "
            f"{f(r['speedup'], '{:.0%}')} | {'yes' if r['green'] else 'NO'} | {f(r['tokens'], '{:,.0f}')} | "
            f"{f(r['minutes'], '{:.1f}')} |")
    lines += ["", "Per-run details: see report.md in each run folder."]
    path = out_dir / "comparison.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
