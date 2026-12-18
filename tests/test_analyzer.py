from modernizer import analyzer, java_parser as jp

from conftest import SAMPLE


def rules_for(source: str, method: str) -> set[str]:
    m = next(m for m in jp.methods(source) if m.sig.name == method)
    return {f.rule for f in analyzer.analyze_method("X.java", m).findings}


def test_detects_legacy_patterns_in_sample(sample_source):
    inv = sample_source("InventoryService.java")
    assert {"raw-type", "legacy-collection"} <= rules_for(inv, "findByCategory")
    assert {"nested-loop", "deep-nesting"} <= rules_for(inv, "lowStock")
    assert "boxing-constructor" in rules_for(inv, "totalStockValue")

    rep = sample_source("ReportGenerator.java")
    assert "string-concat-in-loop" in rules_for(rep, "csvReport")
    assert "legacy-collection" in rules_for(rep, "header")  # StringBuffer

    csv = sample_source("CsvImporter.java")
    assert {"manual-resource-close", "swallowed-exception"} <= rules_for(csv, "importProducts")


def test_clean_code_has_no_findings():
    code = """class A {
        java.util.List<String> names(java.util.List<String> in) {
            StringBuilder sb = new StringBuilder();
            for (String s : in) { sb.append(s); }
            return java.util.List.of(sb.toString());
        }
    }"""
    assert rules_for(code, "names") == set()


def test_string_concat_outside_loop_is_fine():
    code = 'class A { String f(String a) { String s = ""; s += a; return s; } }'
    assert "string-concat-in-loop" not in rules_for(code, "f")


def test_class_level_findings():
    findings = analyzer.analyze_class_level("R.java", "class R { private static final java.text.SimpleDateFormat F = null; private java.util.Hashtable t; }")
    assert {f.rule for f in findings} == {"shared-format-field", "legacy-collection", "raw-type"}


def test_cyclomatic_complexity():
    m = jp.methods("class A { int f(int a, boolean b) { if (a > 1 && b) return 1; for (;;) {} } }")[0]
    assert analyzer.cyclomatic(m.node) == 4  # 1 + if + && + for


def test_plan_groups_field_findings_into_class_targets():
    an = analyzer.analyze_project(SAMPLE / "src/main/java", ["Benchmark.java"])
    targets = analyzer.plan(an, max_targets=10)
    kinds = {t.label: t.kind for t in targets}
    assert kinds["class InventoryService"] == "class"
    assert kinds["class ReportGenerator"] == "class"
    assert any(label.startswith("PriceCalculator.linePrice") for label in kinds)
    assert [t.score for t in targets] == sorted((t.score for t in targets), reverse=True)
    assert not any("Benchmark" in t.label for t in targets)
