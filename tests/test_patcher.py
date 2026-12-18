import pytest

from modernizer import java_parser as jp, patcher
from modernizer.patcher import PatchRejected, ParsedAnswer

SRC = """package p;

import java.util.Vector;

public class A {
    private int n;

    public int total(Vector v) {
        int t = 0;
        for (int i = 0; i < v.size(); i++) {
            t += ((Integer) v.get(i)).intValue();
        }
        return t;
    }

    public int other() { return n; }
}
"""
KEY = ("total", ("Vector",))


def answer(code: str, imports=()):
    return ParsedAnswer(code, list(imports))


def test_parse_answer_splits_imports_and_code():
    raw = "Here you go:\n```java\nimport java.util.List;\n\npublic int f() {\n    return 1;\n}\n```\n"
    parsed = patcher.parse_answer(raw)
    assert parsed.imports == ["import java.util.List;"]
    assert parsed.code.startswith("public int f()")


def test_parse_answer_without_code():
    with pytest.raises(PatchRejected):
        patcher.parse_answer("I cannot do that.")


def test_method_patch_replaces_reindents_and_keeps_rest():
    new = """public int total(Vector v) {
    int t = 0;
    for (Object o : v) {
        t += (Integer) o;
    }
    return t;
}"""
    out = patcher.apply_method_patch(SRC, KEY, answer(new))
    assert "for (Object o : v) {\n            t += (Integer) o;" in out
    assert "public int other() { return n; }" in out
    assert not jp.has_syntax_errors(out)


def test_signature_change_is_rejected():
    with pytest.raises(PatchRejected, match="Expected exactly one method"):
        patcher.apply_method_patch(SRC, KEY, answer("public int total(java.util.List v) { return 0; }"))
    with pytest.raises(PatchRejected, match="Signature changed"):
        patcher.apply_method_patch(SRC, KEY, answer("public long total(Vector v) { return 0; }"))


def test_generifying_is_allowed():
    out = patcher.apply_method_patch(SRC, KEY, answer("public int total(Vector<Integer> v) { return v.stream().mapToInt(Integer::intValue).sum(); }"))
    assert "Vector<Integer> v" in out


def test_private_helpers_allowed_public_helpers_rejected():
    ok = "public int total(Vector v) { return sum(v); }\n\nprivate static int sum(Vector v) { return 0; }"
    assert "private static int sum" in patcher.apply_method_patch(SRC, KEY, answer(ok))
    bad = "public int total(Vector v) { return sum(v); }\n\npublic static int sum(Vector v) { return 0; }"
    with pytest.raises(PatchRejected, match="must be private"):
        patcher.apply_method_patch(SRC, KEY, answer(bad))


def test_syntax_error_rejected():
    with pytest.raises(PatchRejected, match="does not parse"):
        patcher.apply_method_patch(SRC, KEY, answer("public int total(Vector v) { return 0 }"))


def test_third_party_import_rejected():
    with pytest.raises(PatchRejected, match="not allowed"):
        patcher.apply_method_patch(SRC, KEY, answer("public int total(Vector v) { return 0; }",
                                                    ["import com.google.common.collect.Lists;"]))


def test_fix_imports_adds_missing_and_drops_unused():
    src = "package p;\n\nimport java.util.Vector;\n\nclass A { java.util.List<String> f() { return new ArrayList<>(); } }\n"
    out = patcher.fix_imports(src, [])
    assert "import java.util.ArrayList;" in out
    assert "import java.util.Vector;" not in out


def test_class_patch_guards_public_api():
    src = "package p;\npublic class A {\n  public int f(java.util.List l) { return 0; }\n  public int g() { return 1; }\n}\n"
    good = "package p;\npublic class A {\n  public int f(java.util.List<String> l) { return 0; }\n  public int g() { return 1; }\n  private int h() { return 2; }\n}\n"
    assert "private int h()" in patcher.apply_class_patch(src, answer(good))
    missing = "package p;\npublic class A {\n  public int f(java.util.List l) { return 0; }\n}\n"
    with pytest.raises(PatchRejected, match="Public API changed"):
        patcher.apply_class_patch(src, answer(missing))
    renamed = good.replace("class A", "class B")
    with pytest.raises(PatchRejected, match="class name"):
        patcher.apply_class_patch(src, answer(renamed))


def test_check_test_class():
    code = "package p;\nimport org.junit.jupiter.api.Test;\nclass ATest { @Test void t() {} }\n"
    assert patcher.check_test_class(code, "p", "ATest") == code
    with pytest.raises(PatchRejected):
        patcher.check_test_class(code.replace("@Test void", "@Test @Disabled void"), "p", "ATest")
    with pytest.raises(PatchRejected):
        patcher.check_test_class(code, "p", "OtherTest")
