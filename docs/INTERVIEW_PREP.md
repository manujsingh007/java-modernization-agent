# Interview prep: how to explain this project

## 30-second pitch

"I built an LLM agent that modernizes legacy Java code safely. It parses the code with tree-sitter,
finds outdated patterns like raw types, `Hashtable`, string concatenation in loops or deeply nested
logic, and ranks what to fix. For each target it asks an LLM for a behaviour-preserving rewrite. Before
anything is built, guardrails check the syntax, the public API and the imports. Then Maven compiles it
and runs the tests. If it fails, the compiler errors or failing assertions go back to the model so it can
repair its mistake, and if it still fails the change is rolled back. If code has too little test
coverage, the agent first writes characterization tests that pin down the current behaviour. Each run
produces a report with findings, coverage and a benchmark before and after, and an evaluation command
compares models against a rule-based baseline."

## Why this fits the Siemens role

| Job ad | In the project |
|---|---|
| AI agents and agentic workflows for code analysis, refactoring, optimization | The whole loop: analyse → plan → propose → verify → repair → commit |
| Continuous code improvement with automated testing | Every change gated by `mvn test`; characterization-test generation for uncovered code |
| Implement **and evaluate** agent-based solutions | `modernizer eval`: acceptance rate, attempts per accepted change, findings removed, coverage, speed, tokens |
| Energy-efficient engineering, greener code | Rules target wasteful code (O(n²) concat, hand-written sorts); benchmark reports wall and CPU time |
| Python + a C-family language | Agent in Python; target code Java 17 with Maven, JUnit 5, JaCoCo |
| LLMs (GPT, Llama) for code analysis/generation | Gemini, any OpenAI-compatible API (GPT), local Llama/Qwen via Ollama |
| Document results for knowledge transfer | Markdown run report per run, README with design decisions |

## Walk through the flow (follow it in the code)

1. **`analyzer.py`: analyse.** tree-sitter builds a syntax tree (concrete syntax tree, robust to
   errors). Rules walk the tree: e.g. a `type_identifier` called `List` whose parent is not a
   `generic_type` is a raw type. Cyclomatic complexity = 1 + number of decision points
   (`if`, loops, `catch`, `case`, `?:`, `&&`, `||`). Coverage comes from the JaCoCo XML report.
2. **`analyzer.plan`: plan.** Score = sum of rule weights × (1 + complexity/10). If a *field* has a
   finding (e.g. `private Hashtable products`), the whole class becomes one target, because the field
   and every method that uses it must change together.
3. **`agent._generate_tests`: safety net.** If coverage is below 60 %, the model writes a
   `<Class>GeneratedTest`. It must pass on the **unchanged** code, otherwise it is fed back and retried.
   No passing tests means the target is skipped.
4. **`prompts.py` + `refactorers.py`: propose.** The prompt has strict rules (same behaviour, same
   signatures, JDK only), a compact class outline for context, the code, and the findings with
   advice per rule. Answer format: one fenced java block. Simple to parse, works with small local models
   too (JSON with code inside it often breaks).
5. **`patcher.py`: guardrails.** Parse the answer, splice the method in by byte offsets from the
   syntax tree, re-indent, fix imports. Reject: syntax errors, changed signatures, new public methods,
   non-JDK imports, oversized rewrites.
6. **`verifier.py`: verify.** `mvn test` in a copied git workspace. Parse compiler errors from the
   Maven log and test failures from the surefire XML reports, trim them, and return them as feedback.
7. **`agent.py`: decide.** Green → `git commit`. Red → restore the file, retry with the feedback
   (max 3). Identical proposal twice → give up early.
8. **`report.py` / `evaluate.py`: measure.** Findings by rule, tests, coverage, interleaved benchmark,
   token usage; comparison table across strategies.

## Concepts you should be able to explain

| Concept | One-line explanation |
|---|---|
| Agent vs. single LLM call | An agent runs a loop: it acts (proposes code), observes the result (build output) and decides the next step. Here the tools are the parser, the build and git. |
| Self-repair / feedback loop | Feeding compiler errors or failing assertions back into the next prompt. Small models often fix their own mistake once they see the error. |
| Guardrails | Deterministic checks around a non-deterministic model. Cheap ones first, the expensive build last. |
| Characterization tests | Tests that record what legacy code *currently does* (Michael Feathers, *Working Effectively with Legacy Code*). They make refactoring safe; they are not proof the code is right. |
| Behaviour-preserving refactoring | Change structure, not behaviour. Bugs found along the way are a separate change. |
| Type erasure | Java generics exist only at compile time. `List` and `List<Product>` have the same erasure, so generifying a signature is binary compatible. That's why the API check compares erased signatures. |
| tree-sitter vs. regex | A parser knows that `Vector` in a comment or a string is not code; regex doesn't. tree-sitter also gives exact byte ranges for splicing. |
| Cyclomatic complexity | Number of independent paths through a method; high values mean hard to test and understand. |
| JaCoCo | Java code coverage tool; a Java agent instruments bytecode during tests and writes an XML/HTML report. |
| Why the benchmark alternates A/B | Background load and CPU frequency drift over time. Alternating the baseline and new build spreads that noise evenly; I report the median. |
| CPU time as energy proxy | On the same machine, energy used scales roughly with CPU time. Real measurement would use RAPL counters or a power meter. |
| Temperature | Sampling randomness. 0.2 here: we want consistent, conservative code, not creativity. |
| Evaluation with repeats | LLM output varies run to run, so I compare means over several runs, not one lucky run. |
| Baseline | Without one you can't say what the LLM adds. The regex baseline shows that naïve rewrites mostly don't compile. |

## The legacy patterns (be ready to show the fix)

| Rule | Example | Modern fix | Why it matters |
|---|---|---|---|
| raw-type | `List result = new ArrayList();` | `List<Product> result = new ArrayList<>();` | Type safety, no casts |
| legacy-collection | `Hashtable`, `Vector`, `Enumeration`, `StringBuffer` | `HashMap`/`ConcurrentHashMap`, `ArrayList`, for-each, `StringBuilder` | Old classes synchronize every call |
| boxing-constructor | `new Integer(5)` | `Integer.valueOf(5)` or primitive | Deprecated since Java 9, allocates |
| string-concat-in-loop | `out = out + line;` | `StringBuilder` / `String.join` / `Collectors.joining` | Each `+` copies the whole string: O(n²) |
| manual-resource-close | `finally { reader.close(); }` | `try (BufferedReader r = ...)` | Shorter, can't forget, keeps suppressed exceptions |
| nested-loop | hand-written bubble sort | `list.sort(Comparator.comparingInt(Product::getQuantity).thenComparing(Product::getSku))` | O(n²) → O(n log n) |
| shared-format-field | `static SimpleDateFormat` | `DateTimeFormatter` (immutable) | `SimpleDateFormat` is not thread-safe |
| deep-nesting / complexity | if-in-if-in-if | guard clauses, `switch` expressions, helpers | Readability, testability |

## Likely questions and good answers

**How do you know the LLM didn't change behaviour?**
I don't know it for certain. I reduce the risk in layers: the API must stay the same, the code must
compile, existing tests must pass, and if coverage is low the agent writes characterization tests first.
The remaining risk is behaviour the tests don't cover, which is why low-coverage code without tests is
skipped instead of refactored.

**What if the model writes tests that just assert whatever?**
Generated tests must pass on the original code, so they can only encode current behaviour. Weak tests
(few assertions) are the real risk; a next step would be mutation testing (PIT) to measure whether the
tests actually catch changes.

**Why not let the LLM rewrite the whole repo at once?**
Small units give small diffs that are easy to review, precise error feedback and cheap rollbacks.
Classes are only rewritten whole when a field has to change.

**Why no LangChain/LangGraph?**
The loop is simple and deterministic around one model call. A framework would add abstraction without
adding capability. I'd consider one for multi-agent setups, e.g. a separate reviewer agent.

**How would you scale this to a real codebase?**
Run targets in parallel in separate workspaces, run only the tests affected by a change, cache
analysis, open one pull request per accepted change for human review, and run it in CI as continuous
improvement.

**What would you improve next?**
Mutation testing to judge generated tests, a reviewer agent that critiques diffs before the build,
Gradle support, and energy measured with RAPL instead of CPU time.

**What was hardest?**
Making the checks robust to how models answer: extra prose, imports inside the code block, javadoc,
different indentation, modern syntax. That's why parsing uses tree-sitter and the answer format is a
single code block.

## Things to try before an interview

1. `make analyze` and explain each finding on `InventoryService`.
2. `make baseline` and read `runs/*/report.md`: why was each target rolled back or skipped?
3. With a Gemini key: `make run` and read the diffs. Pick one accepted change and explain it line by line.
4. Read `tests/test_agent.py::test_end_to_end_with_maven`: it shows the whole loop including a
   caught bug.
5. Change a prompt rule in `prompts.py`, rerun, and compare the reports.
