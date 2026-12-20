import random
import re
import time

import pytest
from lxml import etree

from normata import sources, validate, xsd
from normata.policy import Policy, PolicyError

pytestmark = pytest.mark.usefixtures("official")
XSI_NIL = "{http://www.w3.org/2001/XMLSchema-instance}nil"


def _rewrite(path, change):
    tree = etree.parse(str(path))
    change(tree.getroot())
    tree.write(str(path), xml_declaration=True, encoding="UTF-8")


def _first_value(root, entity, name):
    ns = root.nsmap[None]
    return root.find(f"{{{ns}}}{entity}/{{{ns}}}{name}")


@pytest.mark.parametrize("name", sources.names("example"))
def test_official_examples_conform(name):
    r = validate.validate([sources.path("example", name)])
    assert r.conforms, [f for f in r.findings if f.severity == "error"]
    assert r.files[0].xsd_valid is True
    assert r.files[0].format == name


def test_missing_element(example):
    p = example("GL")

    def drop(root):
        el = _first_value(root, "GL_Trial_Balance", "Fiscal_Year")
        el.getparent().remove(el)

    _rewrite(p, drop)
    r = validate.validate([p])
    f = next(f for f in r.findings if f.code == "missing")
    assert (f.severity, f.entity, f.row, f.element, f.element_id) == (
        "error",
        "GL_Trial_Balance",
        1,
        "Fiscal_Year",
        "010108001",
    )
    assert r.files[0].xsd_valid is False
    assert not [f for f in r.findings if f.code == "xsd"]


def test_bad_date_and_nil(example):
    p = example("GL")

    def change(root):
        _first_value(root, "GL_Trial_Balance", "Balance_As_Of_Date").text = "2021/10/31"
        el = _first_value(root, "GL_Trial_Balance", "Fiscal_Year")
        el.text = None
        el.set(XSI_NIL, "true")

    _rewrite(p, change)
    codes = {(f.element, f.code) for f in validate.validate([p]).findings if f.severity == "error"}
    assert codes == {("Balance_As_Of_Date", "type"), ("Fiscal_Year", "nil")}


def test_text_only_breach_is_a_warning(example):
    """A value the XSD accepts but the standard text does not: the file conforms, with a warning."""
    p = example("GL")

    def empty(root):
        root.find(".//{*}GL_Details/{*}JE_Header_Description").text = ""

    _rewrite(p, empty)
    r = validate.validate([p])
    assert r.conforms
    w = [f for f in r.findings if f.severity == "warning" and f.element == "JE_Header_Description"]
    assert [f.code for f in w] == ["required"]


def test_policy_switches_which_source_decides(example):
    """The basis stays with each finding; the policy alone decides what is an error."""
    p = example("GL")

    def change(root):
        root.find(".//{*}GL_Details/{*}JE_Header_Description").text = ""  # breaches the text
        _first_value(root, "GL_Trial_Balance", "Balance_As_Of_Date").text = "2021/10/31"  # breaches the XSD

    _rewrite(p, change)

    def levels(policy):
        r = validate.validate([p], lxml_check=False, policy=policy)
        got = {(f.basis, f.code): f.severity for f in r.findings if f.code in ("required", "type")}
        return r.conforms, got

    assert levels(Policy()) == (False, {("text", "required"): "warning", ("xsd", "type"): "error"})
    assert levels(Policy("text")) == (False, {("text", "required"): "error", ("xsd", "type"): "warning"})
    assert levels(Policy("both")) == (False, {("text", "required"): "error", ("xsd", "type"): "error"})
    # the most specific override wins: element and code, element, code, basis
    eid = validate.validate([p], lxml_check=False).findings
    desc = next(f.element_id for f in eid if f.code == "required")
    ok = Policy.parse("both", ["xsd=warning", "required=ignore", f"{desc}:required=warning"])
    assert levels(ok)[1] == {("text", "required"): "warning", ("xsd", "type"): "warning"}
    assert levels(Policy.parse("xsd", ["text=ignore"])) == (False, {("xsd", "type"): "error"})


@pytest.mark.parametrize("policy", [Policy("text"), Policy.parse("xsd", ["xsd=warning"])])
def test_policy_keeps_lxml_explained(example, policy):
    """Which of lxml's errors normata explains does not depend on the policy."""
    p = example("GL")

    def drop(root):
        el = _first_value(root, "GL_Trial_Balance", "Fiscal_Year")
        el.getparent().remove(el)

    _rewrite(p, drop)
    r = validate.validate([p], policy=policy)
    assert [f.code for f in r.findings if f.basis == "xsd"] == ["missing"]


@pytest.mark.parametrize(
    ("decides", "settings"), [("neither", []), ("xsd", ["type"]), ("xsd", ["type=fatal"]), ("xsd", ["Bad Key=error"])]
)
def test_policy_refused(decides, settings):
    with pytest.raises(PolicyError):
        Policy.parse(decides, settings)


def test_foreign_keys_across_files(official):
    alone = validate.validate([sources.path("example", "GL")])
    assert any(n.code == "key-not-checked" and n.element == "GL_Account_Number" for n in alone.notes)
    both = validate.validate([sources.path("example", "GL"), sources.path("example", "BAS")])
    assert not any(n.code == "key-not-checked" and n.element == "GL_Account_Number" for n in both.notes)


def test_conflict_notes():
    r = validate.validate([sources.path("example", "SALE")])
    assert any(n.code == "conflict-type" and n.element == "Payment_Time" for n in r.notes)


def test_not_a_cicpa_file(tmp_path):
    p = tmp_path / "x.xml"
    p.write_text("<Other/>")
    r = validate.validate([p])
    assert [f.code for f in r.findings] == ["root"]


def test_syntax_error(tmp_path, example):
    p = example("GL")
    p.write_bytes(p.read_bytes()[:-40])
    r = validate.validate([p])
    assert "syntax" in {f.code for f in r.findings}
    assert not r.conforms


def _mutate(root, schema, rnd):
    ents = [e for e in root if isinstance(e.tag, str)]
    e = rnd.choice(ents)
    kids = [k for k in e if isinstance(k.tag, str)]
    k = rnd.choice(kids)
    f = {x.name: x for x in schema.entities[etree.QName(e).localname]}[etree.QName(k).localname]
    kind = rnd.choice(["del", "dup", "swap", "unknown", "type", "long", "nil", "digits", "fraction", "entity-order"])
    if kind == "del":
        e.remove(k)
    elif kind == "dup":
        k.addnext(etree.fromstring(etree.tostring(k)))
    elif kind == "swap" and len(kids) > 1:
        i = kids.index(k)
        nxt = kids[(i + 1) % len(kids)]
        e.remove(nxt)
        e.insert(i, nxt)
    elif kind == "unknown":
        k.addnext(etree.Element(f"{{{schema.namespace}}}Unknown_Element"))
    elif kind == "type" and f.base != "xs:string":
        k.text = "not-a-value"
    elif kind == "long" and f.base == "xs:string":
        k.text = "x" * ((f.max_length or f.length or 3) + 1)
    elif kind == "nil":
        k.text = None
        k.set(XSI_NIL, "true")
    elif kind == "digits" and f.base == "xs:decimal":
        k.text = "1" * ((f.total_digits or 5) + 1)
    elif kind == "fraction" and f.base == "xs:decimal":
        k.text = "1." + "1" * ((f.fraction_digits or 0) + 1)
    elif kind == "entity-order" and len(ents) > 1:
        root.remove(ents[-1])
        root.insert(0, ents[-1])


def test_agrees_with_lxml(tmp_path):
    """normata's own checks find an error exactly when lxml finds the file invalid, and every lxml error is on a line
    where normata found one, on random breakages of the official examples."""
    rnd = random.Random(20261217)
    for i in range(200):
        name = rnd.choice(sources.names("example"))
        root = etree.fromstring(sources.read("example", name))
        _mutate(root, xsd.official(name), rnd)
        p = tmp_path / f"{i}.xml"
        p.write_bytes(etree.tostring(root, xml_declaration=True, encoding="UTF-8"))
        r = validate.validate([p])
        ours = [f for f in r.findings if f.severity == "error" and f.code != "xsd"]
        unexplained = [f for f in r.findings if f.code == "xsd"]
        assert bool(ours) == (r.files[0].xsd_valid is False), (name, ours)
        assert not unexplained, (name, unexplained)


@pytest.mark.parametrize(
    "old, new",
    [
        ("<Fiscal_Year>2021<", "<Fiscal_Year><!--c-->2021<"),  # a comment splits a value: still valid
        ("<Fiscal_Year>2021<", "<Fiscal_Year>20<?pi x?>210<"),  # and its length counts both parts
        ("<Fiscal_Year>2021<", "<Fiscal_Year a='1'>2021<"),  # no attributes in the XSD
        ("<GL_Account_Number>", "x<GL_Account_Number>"),  # text inside a row
        ("</GL_Trial_Balance>", "</GL_Trial_Balance>x"),  # text between rows
        ("</GL>", "x</GL>"),  # text after the last row
        ("<Fiscal_Year>2021<", "<Fiscal_Year xsi:nil='yes'>2021<"),  # xsi:nil not an xs:boolean
        ("<Fiscal_Year>2021<", "<Fiscal_Year xsi:nil=' false '>2021<"),  # any xsi:nil on an element not nillable
        ("<Bill_Date>2014-03-01<", "<Bill_Date xsi:nil='0'>2014-03-01<"),  # xsi:nil false on a nillable one: valid
        ("<GL_Trial_Balance>", "<GL_Trial_Balance xsi:nil='false'>"),  # rows are not nillable
        ("<Fiscal_Year>2021<", "<Fiscal_Year xsi:foo='1'>2021<"),  # an xsi attribute the XSD does not allow
        ("<Fiscal_Year>2021<", "<Fiscal_Year xsi:type='Nope'>2021<"),  # an undefined type
        (
            "<Fiscal_Year>2021<",
            "<Fiscal_Year xmlns:q='http://www.w3.org/2001/XMLSchema' xsi:type='q:decimal'>2021<",
        ),  # a type not derived from the declared one
        (
            "<Balance_As_Of_Date>2021-10-31<",
            "<Balance_As_Of_Date xmlns:q='http://www.w3.org/2001/XMLSchema' xsi:type='q:date'>2021-10-31<",
        ),  # the declared built-in type itself: valid
        ("<Fiscal_Year>2021</Fiscal_Year>", "<Fiscal_Year xmlns=''>2021</Fiscal_Year>"),  # a value in no namespace
        ("<Fiscal_Year>2021</Fiscal_Year>", "<x:Fiscal_Year xmlns:x='urn:x'>2021</x:Fiscal_Year>"),  # or another
    ],
)
@pytest.mark.parametrize("lxml_check", [False, True])
def test_content_agrees_with_lxml(tmp_path, old, new, lxml_check):
    """Comments, attributes, xsi:nil and xsi:type, namespaces and stray text: normata's own checks agree with lxml, with or without lxml's run."""
    text = sources.read("example", "GL").decode("utf-8")
    assert old in text
    p = tmp_path / "GL.xml"
    p.write_text(text.replace(old, new, 1), encoding="utf-8")
    valid = etree.XMLSchema(etree.fromstring(sources.read("xsd", "GL"))).validate(etree.parse(str(p)))
    r = validate.validate([p], lxml_check=lxml_check)
    assert r.conforms == valid, r.findings
    assert not [f for f in r.findings if f.code == "xsd"]


def test_many_bad_rows_stay_linear(tmp_path):
    """lxml's errors are matched to normata's rows by a sorted lookup: a column missing from every row of a large file
    does not make the run quadratic (8,000 rows took 19 s before)."""
    text = sources.read("example", "GL").decode("utf-8")
    m = re.search(r"<GL_Details>.*?</GL_Details>", text, re.S)
    assert m
    row = re.sub(r"<Bill_Date>[^<]*</Bill_Date>", "", m.group(0), count=1)
    p = tmp_path / "GL.xml"
    p.write_text(text.replace(m.group(0), row * 4000, 1), encoding="utf-8")
    start = time.perf_counter()
    r = validate.validate([p])
    assert time.perf_counter() - start < 10
    assert r.files[0].errors == 4000
    assert not [f for f in r.findings if f.code == "xsd"]


def test_rows_apart_in_every_official_xsd():
    assert all(validate._rows_apart(name) for name in sources.names("xsd"))


def test_large_files_are_validated_in_slices(tmp_path, monkeypatch):
    """A file of more rows than a slice gets the verdict and errors lxml gives the whole file, line for line, an entity
    out of order across two slices included."""
    text = sources.read("example", "GL").decode("utf-8")
    details = re.search(r"<GL_Details>.*?</GL_Details>", text, re.S)
    balance = re.search(r"<GL_Trial_Balance>.*?</GL_Trial_Balance>", text, re.S)
    assert details and balance
    bad = re.sub(r"<Bill_Date>[^<]*</Bill_Date>", "", details.group(0), count=1)
    rows = [details.group(0) if i % 3 else bad for i in range(10)] + [balance.group(0)] + [details.group(0)] * 3
    p = tmp_path / "GL.xml"
    p.write_text(text.replace(details.group(0), "".join(rows), 1), encoding="utf-8")
    parser = etree.XMLParser(huge_tree=True)
    schema = etree.XMLSchema(etree.fromstring(sources.read("xsd", "GL")))
    whole = schema.validate(etree.parse(str(p), parser))
    expected = sorted((e.line, e.message) for e in schema.error_log)
    assert any("GL_Trial_Balance" in m and "not expected" in m for _, m in expected)  # the TB row after the details
    rows_in_file = len(etree.parse(str(p), parser).getroot())
    for size in (2, 4, 5, rows_in_file):
        monkeypatch.setattr(validate, "SLICE", size)
        valid, log = validate._lxml_log(schema, etree.parse(str(p), parser).getroot(), "GL")
        assert (valid, sorted(log)) == (whole, expected), size
    r = validate.validate([p])
    assert r.files[0].xsd_valid is False and not [f for f in r.findings if f.code == "xsd"]


def test_slices_keep_root_text_and_skip_comments(monkeypatch):
    """Text before the first row and a comment at a slice's edge give the errors lxml gives the whole file."""
    text = sources.read("example", "GL").decode("utf-8")
    details = re.search(r"<GL_Details>.*?</GL_Details>", text, re.S)
    balance = re.search(r"<GL_Trial_Balance>.*?</GL_Trial_Balance>", text, re.S)
    assert details and balance
    rows = [details.group(0)] * 3 + ["<!-- x -->", balance.group(0)] + [details.group(0)] * 3
    root = re.search(r"<GL\b[^>]*>", text)
    assert root
    text = text.replace(root.group(0), root.group(0) + "junk", 1).replace(details.group(0), "".join(rows), 1)
    schema = etree.XMLSchema(etree.fromstring(sources.read("xsd", "GL")))
    whole = schema.validate(etree.fromstring(text.encode()))
    expected = sorted((e.line, e.message) for e in schema.error_log)
    assert any("Character content" in m for _, m in expected)
    monkeypatch.setattr(validate, "SLICE", 4)
    valid, log = validate._lxml_log(schema, etree.fromstring(text.encode()), "GL")
    assert (valid, sorted(log)) == (whole, expected)


def test_slices_count_errors_on_one_line(monkeypatch):
    """A file without line breaks: each row's error is on line 1 with the same message, and the slices count all."""
    text = sources.read("example", "GL").decode("utf-8")
    details = re.search(r"<GL_Details>.*?</GL_Details>", text, re.S)
    assert details
    bad = re.sub(r"<Bill_Date>[^<]*</Bill_Date>", "", details.group(0), count=1)
    text = re.sub(r">\s+<", "><", text.replace(details.group(0), bad * 7, 1))
    schema = etree.XMLSchema(etree.fromstring(sources.read("xsd", "GL")))
    whole = schema.validate(etree.fromstring(text.encode()))
    expected = sorted((e.line, e.message) for e in schema.error_log)
    assert len(expected) == 7
    for size in (2, 3):
        monkeypatch.setattr(validate, "SLICE", size)
        valid, log = validate._lxml_log(schema, etree.fromstring(text.encode()), "GL")
        assert (valid, sorted(log)) == (whole, expected), size
