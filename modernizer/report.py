"""Markdown run report: what was changed, why, how it was verified, and what it bought."""
from __future__ import annotations

from pathlib import Path

ICON = {"accepted": "accepted", "rejected": "rolled back", "skipped": "skipped"}


def _pct(x):
    return "n/a" if x is None else f"{x:.0%}"


def _num(x, fmt="{:.1f}"):
    return "n/a" if x is None else fmt.format(x)


def _delta(before, after):
    if before in (None, 0) or after is None:
        return ""
    return f" ({(after - before) / before:+.0%})"


def write_report(result, workspace, path: Path) -> None:
    r = result
    rules = sorted(set(r.findings_before) | set(r.findings_after))
    total_before, total_after = sum(r.findings_before.values()), sum(r.findings_after.values())
    lines = [
        f"# Modernization report: {r.project}",
        "",
        f"Strategy **{r.strategy}** ({r.model}), started {r.started}, took {r.seconds:.0f}s.",
        "",
        "## Summary",
        "",
        "| Metric | Before | After |",
        "|---|---|---|",
        f"| Findings (legacy patterns) | {total_before} | {total_after}{_delta(total_before, total_after)} |",
        f"| Unit tests | {r.baseline_tests} | {r.final_tests} |",
        f"| Line coverage | {_pct(r.coverage_before)} | {_pct(r.coverage_after)} |",
        f"| Benchmark median (ms) | {_num(r.bench_ms_before)} | {_num(r.bench_ms_after)}{_delta(r.bench_ms_before, r.bench_ms_after)} |",
        f"| CPU time per benchmark run (s) | {_num(r.cpu_s_before, '{:.2f}')} | {_num(r.cpu_s_after, '{:.2f}')}{_delta(r.cpu_s_before, r.cpu_s_after)} |",
        f"| Final build green | yes | {'yes' if r.final_ok else '**NO**'} |",
        "",
        f"Targets: {len(r.outcomes)} planned, **{r.accepted} accepted**, "
        f"{sum(o.status == 'rejected' for o in r.outcomes)} rolled back, "
        f"{sum(o.status == 'skipped' for o in r.outcomes)} skipped. "
        f"Builds run: {r.build_runs} ({r.build_seconds:.0f}s). "
        f"Model calls: {r.llm_calls}, tokens in/out: {r.input_tokens}/{r.output_tokens}.",
        "",
        "## Findings by rule",
        "",
        "| Rule | Before | After |",
        "|---|---|---|",
        *[f"| {rule} | {r.findings_before.get(rule, 0)} | {r.findings_after.get(rule, 0)} |" for rule in rules],
        "",
        "## Targets",
        "",
    ]
    for i, o in enumerate(r.outcomes, 1):
        lines.append(f"### {i}. {o.label}: {ICON.get(o.status, o.status)}")
        lines.append("")
        lines.append(f"Rules: {', '.join(o.rules)}. Coverage before: {_pct(o.coverage_before)}."
                     + (f" Characterization tests written first: {o.tests_generated}." if o.tests_generated else ""))
        if o.reason:
            lines.append(f"Reason: {o.reason}.")
        lines.append("")
        for j, a in enumerate(o.attempts, 1):
            msg = a.message.strip().splitlines()
            head = msg[0] if msg else ""
            lines.append(f"- attempt {j}: **{a.stage}** - {head}")
            for extra in msg[1:6]:
                lines.append(f"  `{extra.strip()[:160]}`")
        if o.commit:
            lines += ["", "<details><summary>Diff</summary>", "", "```diff", workspace.show(o.commit).strip(), "```",
                      "", "</details>"]
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")
