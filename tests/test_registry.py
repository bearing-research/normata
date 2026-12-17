import pytest

from normata import registry
from normata.registry import Representation


def test_counts():
    reg = registry.load()
    assert len(reg.elements) == 2457
    assert len(reg.tables) == 265
    assert len(reg.xsds()) == 17


def test_every_representation_parses():
    for e in registry.load().elements.values():
        assert e.representation.kind


def test_known_element():
    e = registry.load().elements["010107001"]
    assert (e.zh, e.en, e.repr, e.required) == ("会计科目编号", "GL_Account_Number", "C..100", True)


def test_foreign_keys_resolved():
    cols = [c for t in registry.load().tables.values() for c in t.columns if c.foreign_key]
    unresolved = [c for c in cols if c.ref_entity is None]
    assert len(cols) > 1000
    assert [c.element_id for c in unresolved] == ["011313001"]  # refers to any of ten tables
    assert all(c.ref_text for c in unresolved)


@pytest.mark.parametrize(
    ("type_", "text", "want"),
    [
        ("字符型", "C..25", Representation("string", max_length=25)),
        ("字符型", "C3", Representation("string", length=3)),
        ("字符型", "C..ul", Representation("string")),
        ("布尔型", "C1", Representation("boolean", length=1)),
        ("数值型", "N..22,4", Representation("decimal", total_digits=22, fraction_digits=4)),
        ("数值型", "N19", Representation("integer", total_digits=19, fraction_digits=0)),
        ("日期时间型", "YYYYMMDDThhmmss", Representation("compact_datetime")),
    ],
)
def test_representation(type_, text, want):
    assert Representation.parse(type_, text) == want


def test_unknown_representation():
    with pytest.raises(ValueError):
        Representation.parse("字符型", "X9")
