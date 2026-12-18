# Java Modernization Agent

An LLM agent that modernizes legacy Java code **without breaking it**. It finds outdated patterns,
asks a language model for behaviour-preserving rewrites, and accepts a change only after the project
compiles and its tests pass. If a class has too few tests to be refactored safely, the agent first writes
characterization tests for it. Every run ends with a report: what changed, how it was verified, and what
it bought in code quality, test coverage and runtime.

```
analyse ──> plan ──> safety net? ──> propose ──> guardrails ──> build + test ──> commit
   (tree-sitter,      (JaCoCo; write      (LLM)    (API, syntax,   (Maven/JUnit)      │
    complexity,        tests if            ▲         imports)           │             │
    coverage)          coverage is low)    └──── error feedback ◄───────┘ (roll back) │
                                                                                      ▼
                                                     report: findings, coverage, benchmark, diffs
```

## Why

Most legacy code is not hard to rewrite, it is hard to rewrite *safely*. An LLM produces plausible
code quickly, but plausible is not the same as correct. This project treats the model as a proposal
generator inside an engineering loop: static analysis decides what to change, guardrails reject unsafe
proposals before anything is built, the project's own tests decide what is kept, and failures are fed
back so the model can repair its own mistakes.

## What it does

| Step | How |
|---|---|
| **Analyse** | Parses Java with tree-sitter (handles modern syntax the model may write: `var`, switch expressions, records). 11 rules: raw generic types, `Vector`/`Hashtable`/`StringBuffer`, deprecated boxing constructors, string concatenation in loops, manual `close()` in `finally`, nested loops, deep nesting, long methods, cyclomatic complexity, empty `catch`, static `SimpleDateFormat`. |
| **Plan** | Scores each method by rule weights × complexity. A class whose *fields* are affected becomes one class-wide target (field and methods must change together); everything else is refactored method by method. |
| **Safety net** | Reads JaCoCo coverage. Below a threshold (default 60 %), the agent asks the model for JUnit 5 characterization tests that pin down *current* behaviour, and keeps them only if they pass on the untouched code. No passing tests means no refactoring. |
| **Propose** | Prompt with class outline, the code, the findings and rule-specific guidance. The model may add private helpers. |
| **Guardrails** | Rejected before any build: syntax errors, changed public API (compared on type erasure, so `List` → `List<Product>` is allowed), new non-private methods, imports outside the JDK, oversized rewrites, disabled tests. |
| **Verify** | `mvn test` in a disposable git workspace. Compiler errors and failing assertions go back to the model (up to 3 attempts); otherwise the file is rolled back. |
| **Measure** | Findings before/after, test count and line coverage, and a benchmark of baseline vs. modernized code run alternately (A B A B …) to cancel out machine noise. CPU time is reported as an energy proxy. |
| **Evaluate** | `modernizer eval` runs several strategies on the same project (repeats supported, since LLM output varies) and writes a comparison table. |

Strategies: **Gemini** (default, `gemini-2.5-flash`), **any OpenAI-compatible endpoint** (GPT models, or
local Llama/Qwen models via Ollama, vLLM or LM Studio), and a **rule-based baseline** (regex rewrites,
no model) to measure what the LLM adds.

## Quick start

Requirements: Python 3.11+, JDK 17+, Maven 3.9+.

```bash
pip install -e ".[dev]"

# 1. findings and plan for the bundled legacy project
make analyze

# 2. baseline without an LLM
make baseline

# 3. LLM run (free key from Google AI Studio)
export GEMINI_API_KEY=...
python -m modernizer run samples/legacy-inventory --strategy gemini

# local model instead
ollama pull qwen2.5-coder:7b
python -m modernizer run samples/legacy-inventory --strategy ollama:qwen2.5-coder:7b

# compare strategies, 3 runs each
python -m modernizer eval samples/legacy-inventory --strategies rules,gemini,ollama:qwen2.5-coder:7b --repeats 3
```

Each run writes `runs/<timestamp>-<strategy>/` with `report.md`, `results.json`, `modernization.patch`
and the git workspace with one commit per accepted change.

To use it on your own Maven project, add a `modernizer.toml` (see
[samples/legacy-inventory/modernizer.toml](samples/legacy-inventory/modernizer.toml)) and point the CLI at it.

## The sample project

[`samples/legacy-inventory`](samples/legacy-inventory) is a small inventory service written in Java 1.4
style: `Hashtable` and raw types, a hand-written bubble sort, string concatenation in loops, a shared
`SimpleDateFormat`, nested discount rules. It has 8 JUnit tests and 66 % line coverage, with two classes
almost untested, so the agent has to write tests before it may touch them.

`make analyze` on it:

```
43 findings in 5 files
   17  raw-type
    6  legacy-collection
    5  boxing-constructor
    3  deep-nesting
    3  string-concat-in-loop
   ...
Plan:
  1. [class] class InventoryService  score=59.0  coverage=96%
  2. [class] class ReportGenerator  score=51.7  coverage=31%
  3. [method] CsvImporter.importProducts(Reader)  score=27.0  coverage=96%
  4. [method] PriceCalculator.linePrice(Product, int, String, boolean)  score=10.5  coverage=0%
```

## Results so far

**Rule-based baseline** (measured): 0 of 4 targets accepted. Its `Vector → ArrayList` /
`Hashtable → HashMap` rewrites don't compile (`elements()`, raw casts), the verifier catches it and rolls
back, and it skips the two untested classes because it cannot write tests. The build stays green and the
code is unchanged, which is the point: a weak strategy cannot make the codebase worse.

**End-to-end loop** (integration test, real Maven): on the untested `PriceCalculator`, the agent writes
6 characterization tests (coverage 0 % → 79 %), the first rewrite has an off-by-one in a discount tier
(`qty > 10` instead of `>= 10`), the generated tests catch it, the failure goes back as feedback, and the
second rewrite is accepted: nesting and complexity findings 3 → 0. The model answers in this test are
fixed fixtures, so it tests the loop, not a model.

Run `make eval` with a key to add the LLM rows to this comparison.

## Project layout

```
modernizer/
  java_parser.py   tree-sitter wrapper: methods, signatures, outline, splicing
  analyzer.py      rules, complexity, JaCoCo coverage, planning
  prompts.py       prompt templates (refactor method / class, write tests)
  llm.py           Gemini and OpenAI-compatible clients over HTTP, scripted client for tests
  refactorers.py   LLM strategy and rule-based baseline
  patcher.py       parse answers, guardrails, import fixing
  verifier.py      Maven build/test, surefire parsing, interleaved benchmark
  agent.py         the loop, git workspace, results
  report.py        markdown report
  evaluate.py      strategy comparison
  cli.py           analyze | run | eval
samples/legacy-inventory/   legacy Java 17 Maven project with JUnit 5 + JaCoCo
tests/                      pytest: unit tests + Maven integration tests
```

## Design decisions

- **No agent framework.** The loop is plain Python (`agent.py`). Every step is visible and
  testable, and swapping the model is one class.
- **The build is the judge.** The model never decides whether its own change is correct.
- **Guardrails before builds.** A Maven run costs seconds, a signature check microseconds, so
  cheap checks run first and their message goes straight back to the model.
- **Erasure-aware API check.** Adding generics to a public signature is source and binary compatible, so
  it is allowed; any other signature change is not.
- **Characterization tests, not specification tests.** Before refactoring, tests record what the code
  *does*, including odd behaviour. Refactoring must not change behaviour; fixing bugs is a separate step.
- **Honest benchmarks.** Baseline and modernized classes are compiled side by side and run alternately.
  Wall time is stable to a few percent; CPU time of a JVM varies more (JIT and GC threads), so small CPU
  differences should not be read as savings.

## Limitations

- Maven only (Gradle would be a new `Verifier`).
- Tests can only prove what they check. Characterization tests reduce the risk, they do not remove it.
- Rules are heuristics; e.g. `nested-loop` also flags legitimate nested iteration.
- Class-wide targets are limited to 250 lines to keep prompts focused.

## Tests

```bash
make test-fast   # 27 unit tests, < 1 s
make test        # + 2 integration tests with real Maven builds
```
