from modernizer import java_parser as jp

SRC = """package a.b;

import java.util.List;

public class Foo {
    private int x;

    /** doc */
    public synchronized List find(String name, int... ids) {
        return null;
    }

    Foo(int x) { this.x = x; }
}
"""


def test_methods_and_signatures():
    ms = jp.methods(SRC)
    assert [m.sig.name for m in ms] == ["find", "Foo"]
    find = ms[0]
    assert find.class_name == "Foo"
    assert find.sig.params == ("String", "int...")
    assert find.sig.return_type == "List"
    assert find.sig.modifiers == {"public", "synchronized"}
    assert find.source.startswith("public synchronized List find")  # javadoc is not part of the node
    assert find.start_line == 9 and find.end_line == 11


def test_generic_signature_has_same_key_and_erasure():
    a = jp.methods("class A { public List find(Map m) { return null; } }")[0].sig
    b = jp.methods("class A { public List<String> find(Map<String, Integer> m) { return null; } }")[0].sig
    assert a != b
    assert a.key() == b.key()
    assert a.erased() == b.erased()


def test_modern_syntax_parses():
    code = "class A { int f(int x) { var y = switch (x) { case 1 -> 2; default -> 3; }; return y; } }"
    assert not jp.has_syntax_errors(code)
    assert jp.has_syntax_errors("class A { int f( { }")


def test_blank_comments_and_strings_keeps_offsets():
    code = 'class A { String s = "Vector"; // Vector\n}'
    blanked = jp.blank_comments_and_strings(code)
    assert len(blanked) == len(code)
    assert "Vector" not in blanked


def test_package_class_and_api():
    assert jp.package_name(SRC) == "a.b"
    assert jp.top_level_class(SRC) == "Foo"
    assert {s.name for s in jp.public_api(SRC)} == {"find", "Foo"}
