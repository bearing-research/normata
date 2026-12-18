"""GB/T 24589 (财经信息技术 会计核算软件数据接口): parts 2 (行政事业单位, 2010) and 4 (商业银行, 2011).

These are the two parts of the series the national standards portal lets anyone read and download free (openstd.samr.
gov.cn). Part 1 (企业) is not among them: its 2024 edition adopts ISO 21378:2019 (non-equivalently), so the portal
shows no text, and the 2010 edition is withdrawn, so neither is served. Part 3 (总预算会计, 2011) is withdrawn.

Each part defines its data elements (chapter 4: 标识符, 名称, 说明, 表示, 注释), the tables they form (chapter 5) and,
in its informative Annex A, the XML Schemas of its output files: a file of element types (标准数据元素类型.xsd) and
one schema per class of data (公共档案, 总账, …), whose elements are named in Chinese and carry a fixed `locID`
attribute (the element's six-digit 标识符, or the table's or file's own code).

normata ships what those schemas say as an element list (`data/gbt24589.json`): for each part, its namespace, each
output file's tree of elements (name, locID, occurrence, and for a leaf its type), each type's base and facets
(maxLength, length, enumeration), and from chapter 4 each element's name and 表示. No prose (说明, 注释) and no
schema text is kept. From the list `xsd()` writes each output file's schema, with every type and element local to
it, and `validate()` checks a file against it with lxml.

`build()` (maintainers, with pdfplumber) makes the list from the two PDFs, which `normata fetch --kind gbt` takes
from a directory and checks by hash. Annex A is set in a monospace font whose punctuation pdfplumber reads onto a
line of its own under each line of text (`xselementname="电子账簿"` above `< : >`); the schemas are rebuilt from those
pairs of lines, and every rebuilt schema must compile. `check()` compares the shipped list with the PDFs: the
schemas written from it must state the same facts as the rebuilt ones.
"""

from __future__ import annotations

import copy
import functools
import json
import re
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

from lxml import etree

from normata import sources

XS = "http://www.w3.org/2001/XMLSchema"
PROFILE = "https://datapackage.org/profiles/2.0/datapackage.json"
TYPES_FILE = "标准数据元素类型"


@dataclass(frozen=True)
class Part:
    key: str  # 24589.2: the name of its PDF in data/sources.json
    standard: str
    title: str
    # the target namespace Annex A gives; pdfplumber reads its slashes apart from its letters, so it is written out
    namespace: str
    prefix: str  # the prefix Annex A binds to it, written before a few references to the schema's own types


PARTS = {
    "24589.2": Part(
        "24589.2",
        "GB/T 24589.2—2010",
        "财经信息技术 会计核算软件数据接口 第2部分：行政事业单位",
        "http://sxbw.audit.gov.cn/AccountingSoftwareDataInterfaceStandard/2010/PSGA/XMLSchema",
        "行政事业单位",
    ),
    "24589.4": Part(
        "24589.4",
        "GB/T 24589.4—2011",
        "财经信息技术 会计核算软件数据接口 第4部分：商业银行",
        "http://sxbw.audit.gov.cn/AccountingSoftwareDataInterfaceStandard/2010/Bank/XMLSchema",
        "银行",
    ),
}


class GbtError(Exception):
    """The element list cannot be built or read, or a file cannot be checked against it."""


# --- rebuilding Annex A's schemas from pdfplumber's text -------------------------------------------------------------

_TAGS = sorted(
    (
        "schema include import element complexType simpleType sequence choice all restriction extension "
        "simpleContent complexContent attribute annotation documentation maxLength minLength length totalDigits "
        "fractionDigits enumeration pattern minInclusive maxInclusive minExclusive maxExclusive whiteSpace"
    ).split(),
    key=len,
    reverse=True,
)
_MARK = re.compile(r"^[<>/:?\s]+$")  # a line of the punctuation pdfplumber reads apart
_RUNNING = re.compile(r"^(@@PAGE \d+|GB/T ?24589 ?\.? ?\d ?—20\d\d|\.|\d{1,3}|[ⅠⅡⅢⅣⅤ]+)$")
_ATTR = re.compile(r"([A-Za-z]+)=\"([^\"]*)\"")
_BUILTIN = {"string", "double", "int", "short", "long", "integer", "decimal", "date", "dateTime", "boolean", "float"}
_QNAME_ATTRS = ("ref", "base", "type")


def _lines(text: str):
    for line in text.split("\n"):
        line = line.strip()
        if line and not _RUNNING.match(line):
            yield line


def _tokens(text: str):
    """(kind, body) for each tag: kind is open, close or self; body the tag's letters, its wrapped lines joined."""
    body: list[str] = []
    mark = ""
    for line in _lines(text):
        if _MARK.match(line) and body:
            mark += line.replace(" ", "")
            if not mark.endswith(">"):  # the punctuation line wrapped too
                continue
            text_, m = "".join(body), mark
            body, mark = [], ""
            if m.startswith("</"):
                yield "close", text_
            elif m.endswith("/>"):
                yield "self", text_
            elif "?" in m:
                continue  # the XML declaration
            else:
                yield "open", text_
        else:
            body.append(line)


def _tag(body: str) -> tuple[str, dict[str, str]]:
    if not body.startswith("xs"):
        raise GbtError(f"Annex A: not a schema tag: {body[:80]!r}")
    rest = body[2:]
    for t in _TAGS:
        if rest.startswith(t):
            attrs = {k: re.sub(r"\s+", "", v) for k, v in _ATTR.findall(rest[len(t) :])}
            for k in _QNAME_ATTRS:
                v = attrs.get(k)
                if v is None:
                    continue
                if v.startswith("xs") and v[2:] in _BUILTIN:
                    attrs[k] = "xs:" + v[2:]
            return t, attrs
    raise GbtError(f"Annex A: unknown schema tag: {body[:80]!r}")


def _letters(s: str) -> str:
    return re.sub(r"[^0-9A-Za-z.]", "", s)


def _check_namespace(header: str, part: Part, where: str) -> None:
    """The header must print the part's namespace; the PDF's text keeps its letters, digits and dots only."""
    if _letters(part.namespace) not in _letters(header):
        raise GbtError(f"{where}: the namespace printed is not {part.namespace}")


def _schema(section: str, part: Part) -> etree._Element:
    """One schema of Annex A, from the text after its heading. Documentation is left out."""
    at = section.find('attributeFormDefault="unqualified"')
    end = section.find(">", at)
    if at < 0 or end < 0:
        raise GbtError(f"{part.standard} Annex A: a schema's opening tag was not found")
    _check_namespace(section[:end], part, f"{part.standard} Annex A")
    root = etree.Element(f"{{{XS}}}schema", nsmap={"xs": XS, None: part.namespace})
    root.set("targetNamespace", part.namespace)
    root.set("elementFormDefault", "qualified")
    root.set("attributeFormDefault", "unqualified")
    stack = [root]
    skip = 0
    for kind, body in _tokens(section[end + 1 :]):
        if body.startswith("xsschema"):
            break  # its closing tag
        if "xsdocumentation" in body:  # opens and closes on one line, around prose
            continue
        tag, attrs = _tag(body)
        if tag in ("annotation", "documentation"):
            skip += {"open": 1, "close": -1}.get(kind, 0)
            continue
        if skip:
            continue
        if kind == "close":
            if etree.QName(stack[-1]).localname != tag or len(stack) == 1:
                raise GbtError(f"{part.standard} Annex A: </xs:{tag}> closes <{etree.QName(stack[-1]).localname}>")
            stack.pop()
            continue
        e = etree.SubElement(stack[-1], f"{{{XS}}}{tag}", attrs)
        if kind == "open":
            stack.append(e)
    if len(stack) != 1:
        raise GbtError(f"{part.standard} Annex A: a schema ends with {len(stack) - 1} tags open")
    return root


def _unprefix(root: etree._Element, types: etree._Element, part: Part) -> None:
    """A few references are written with the schema's own prefix (银行:locID), read without its colon: where a name
    is not defined but is once the prefix is taken off, take it off."""
    defined = {e.get("name") for r in (root, types) for e in r if e.get("name")}
    for e in root.iter():
        for k in _QNAME_ATTRS:
            v = e.get(k)
            if v and v not in defined and v.startswith(part.prefix) and v[len(part.prefix) :] in defined:
                e.set(k, v[len(part.prefix) :])


def annex_schemas(text: str, part: Part) -> dict[str, etree._Element]:
    """Annex A's schemas by file name (without .xsd): the types file and one per output file, each with the types
    file's definitions in place of its xs:include (lxml cannot follow a relative path in Chinese)."""
    a = text.find("附 录 A")
    b = text.find("附 录 B", a)
    if a < 0 or b < 0:
        raise GbtError(f"{part.standard}: Annex A not found")
    annex = text[a:b]
    heads = list(re.finditer(r"^A\.?\s*(\d+)\s*(\S+?)类\s*XML\s*大纲.*$", annex, re.M))
    if not heads:
        raise GbtError(f"{part.standard}: Annex A has no schema headings")
    out: dict[str, etree._Element] = {}
    for i, h in enumerate(heads):
        section = annex[h.end() : heads[i + 1].start() if i + 1 < len(heads) else len(annex)]
        name = TYPES_FILE if h.group(2) == "标准元素类型" else h.group(2)
        out[name] = _schema(section, part)
    types = out.get(TYPES_FILE)
    if types is None:
        raise GbtError(f"{part.standard}: Annex A has no {TYPES_FILE}")
    for root in out.values():
        _unprefix(root, types, part)
    for name, root in out.items():
        if name == TYPES_FILE:
            continue
        inc = root.find(f"{{{XS}}}include")
        if inc is None:
            raise GbtError(f"{part.standard} Annex A {name}: no xs:include of {TYPES_FILE}")
        at = list(root).index(inc)
        root.remove(inc)
        for c in reversed(list(types)):
            root.insert(at, copy.deepcopy(c))
        try:
            etree.XMLSchema(root)
        except etree.XMLSchemaParseError as e:
            raise GbtError(f"{part.standard} Annex A {name}: the rebuilt schema does not compile: {e}") from e
    return out


def annex_examples(text: str, part: Part) -> dict[str, etree._Element]:
    """Annex B's example files by output file, rebuilt from pdfplumber's text as Annex A's schemas are: a line of
    letters (an element's name, twice around a value's Chinese characters) above a line of punctuation and ASCII
    (`< >001</ >`: the value's ASCII characters, and the digits of a name such as 辅助项1编号). Where a value has both,
    their order is lost (the characters are joined Chinese first): this is for checking structure and types, not
    values."""
    a = text.find("附 录 B")
    if a < 0:
        raise GbtError(f"{part.standard}: Annex B not found")
    annex = text[a:]
    heads = list(re.finditer(r"^B\.?\s*(\d+)\s*(\S+?)类\s*XML\s*实例.*$", annex, re.M))
    out = {}
    for i, h in enumerate(heads):
        section = annex[h.end() : heads[i + 1].start() if i + 1 < len(heads) else len(annex)]
        out[h.group(2)] = _example(section, part, h.group(2))
    return out


def _example(section: str, part: Part, name: str) -> etree._Element:
    where = f"{part.standard} Annex B {name}"
    lines = list(_lines(section))
    try:
        d = next(k for k, s in enumerate(lines) if s.replace(" ", "") == "<??>" or s.startswith("<?xml"))
        h = next(k for k, s in enumerate(lines) if k > d and s.replace(" ", "").endswith(">") and "//" in s)
    except StopIteration:
        raise GbtError(f"{where}: the root's opening tag was not found") from None
    _check_namespace("".join(lines[d : h + 1]), part, where)
    ns = part.namespace
    root = etree.Element(f"{{{ns}}}{lines[d + 1]}")
    stack = [root]
    i = h + 1
    while i < len(lines) - 1:
        content, mark = lines[i], lines[i + 1]
        i += 2
        if not mark.startswith("<"):
            raise GbtError(f"{where}: expected a tag's punctuation after {content!r}, found {mark!r}")
        while not mark.replace(" ", "").endswith(">") and i < len(lines):  # a wrapped pair
            more = lines[i]
            i += 1
            if re.fullmatch(r"[-.:/0-9A-Za-z<>* ]*", more):
                mark += more
            else:
                content += " " + more
        m = mark.replace(" ", "")
        words = content.split()
        if e := re.fullmatch(r"<\s*(\d*)\s+/>", mark):  # an empty element
            tag = words[0] + e.group(1) + words[1] if e.group(1) else words[0]
            etree.SubElement(stack[-1], f"{{{ns}}}{tag}")
        elif m == "<>":
            stack.append(etree.SubElement(stack[-1], f"{{{ns}}}{content.replace(' ', '')}"))
        elif m == "</>":
            if len(stack) == 1:
                if content.replace(" ", "") == etree.QName(root).localname:
                    return root
                raise GbtError(f"{where}: {content} closes past the root")
            stack.pop()
        elif v := re.fullmatch(r"<(\d*)>(.*)</(\d*)>", m):
            if v.group(1):
                tag, middle = words[0] + v.group(1) + words[1], words[2:-2]
            else:
                tag, middle = words[0], words[1:-1]
            etree.SubElement(stack[-1], f"{{{ns}}}{tag}").text = "".join(middle) + v.group(2)
        else:
            raise GbtError(f"{where}: {mark!r} after {content!r} is not read")
    raise GbtError(f"{where}: the root is not closed")


# --- chapter 4: each element's name and 表示 --------------------------------------------------------------------------

# 说明 may itself say 表示, so the representation is what follows the last 表示 before 注释
_ELEMENT = re.compile(r"标识符:?(\d{6})名称:?(.*?)说明:?.*?表示:?((?:(?!表示).)*?)注释")
_REPR = re.compile(r"(?:[A-Za-z]+(?:\.\.)?\d+(?:\.\d+)?|[A-Za-z]+)")


def text_elements(text: str, part: Part) -> dict[str, dict[str, str]]:
    """Chapter 4's elements by 标识符: name and 表示 (说明 and 注释 are read past, never kept)."""
    a = text.find("数据元素细目")
    a = text.find("数据元素细目", a + 1)  # past the table of contents
    b = text.find("接口文件的输出", a)
    if a < 0 or b < 0:
        raise GbtError(f"{part.standard}: chapter 4 not found")
    body = "".join(_lines(text[a:b]))
    body = re.sub(r"\s+", "", body)
    out: dict[str, dict[str, str]] = {}
    for m in _ELEMENT.finditer(body):
        i, zh, rep = m.group(1), m.group(2).strip(":"), m.group(3).strip(":")
        if not _REPR.fullmatch(rep):
            raise GbtError(f"{part.standard} chapter 4: {i}'s 表示 {rep[:40]!r} is not a representation")
        if i in out and out[i]["zh"] != zh:
            raise GbtError(f"{part.standard} chapter 4: {i} is both {out[i]['zh']} and {zh}")
        out[i] = {"zh": zh, "repr": rep}
    return out


# --- the element list ------------------------------------------------------------------------------------------------


def _occurs(e: etree._Element) -> dict:
    out = {}
    if (v := e.get("minOccurs")) is not None:
        out["minOccurs"] = int(v)
    if (v := e.get("maxOccurs")) is not None:
        out["maxOccurs"] = v if v == "unbounded" else int(v)
    return out


def _locid(e: etree._Element) -> str | None:
    for a in e.iter(f"{{{XS}}}attribute"):
        if a.get("ref") == "locID" and a.getparent() is not None:
            # only the attribute on this element's own type, not on a child's
            owner = a
            while owner is not None and owner.tag != f"{{{XS}}}element":
                owner = owner.getparent()
            if owner is e:
                return a.get("fixed")
    return None


def _node(e: etree._Element, globals_: dict[str, etree._Element], seen: tuple[str, ...] = ()) -> dict:
    """An element as a tree: name, locID, occurrence and either its type (a leaf) or its children in order."""
    occurs = _occurs(e)
    parent = e.getparent()
    is_global = parent is not None and parent.tag == f"{{{XS}}}schema"
    if ref := e.get("ref"):
        if ref in seen or ref not in globals_:
            raise GbtError(f"element ref {ref!r} is not a global element (or refers to itself)")
        e = globals_[ref]
        seen = (*seen, ref)
        is_global = True
    name = e.get("name")
    node: dict = {"name": name}
    if is_global:
        node["global"] = True
    if (lid := _locid(e)) is not None:
        node["locID"] = lid
    node.update(occurs)
    ct = e.find(f"{{{XS}}}complexType")
    if ct is None:
        raise GbtError(f"element {name}: no complexType")
    ext = ct.find(f"{{{XS}}}simpleContent/{{{XS}}}extension")
    if ext is not None:
        node["type"] = ext.get("base")
        return node
    seq = ct.find(f"{{{XS}}}sequence")
    if seq is None or len(ct.findall(f"{{{XS}}}*")) - 1 > len(ct.findall(f"{{{XS}}}attribute")):
        raise GbtError(f"element {name}: only a sequence of elements and attributes is read")
    kids = []
    for c in seq:
        if c.tag != f"{{{XS}}}element":
            raise GbtError(f"element {name}: a {etree.QName(c).localname} in its sequence is not read")
        kids.append(_node(c, globals_, seen))
    node["children"] = kids
    return node


def _types(types_root: etree._Element) -> dict[str, dict]:
    out = {}
    for st in types_root.findall(f"{{{XS}}}simpleType"):
        r = st.find(f"{{{XS}}}restriction")
        if r is None:
            raise GbtError(f"type {st.get('name')}: not a restriction")
        t: dict = {"base": r.get("base")}
        for f in r:
            k = etree.QName(f).localname
            v = f.get("value") or ""
            if k == "enumeration":
                t.setdefault("enumeration", []).append(v)
            elif k in ("maxLength", "minLength", "length", "totalDigits", "fractionDigits"):
                t[k] = int(v)
            else:
                raise GbtError(f"type {st.get('name')}: facet {k} is not read")
        out[st.get("name") or ""] = t
    return out


def _format(root: etree._Element) -> dict:
    """An output file's tree, from its rebuilt schema: the first global element is the file's root."""
    globals_ = {e.get("name") or "": e for e in root.findall(f"{{{XS}}}element")}
    first = root.find(f"{{{XS}}}element")
    if first is None:
        raise GbtError("a schema has no global element")
    return _node(first, globals_)


def _leaves(node: dict, path: tuple[str, ...] = ()):
    path = (*path, node["name"])
    if "children" in node:
        for c in node["children"]:
            yield from _leaves(c, path)
    else:
        yield path, node


def _records(node: dict, path: tuple[str, ...] = ()):
    """The tables: elements with leaf children (a nested group is a table of its own)."""
    path = (*path, node["name"])
    kids = node.get("children", [])
    if any("children" not in c for c in kids):
        yield path, node
    for c in kids:
        if "children" in c:
            yield from _records(c, path)


TS_TYPES = {"xs:string": "string", "xs:double": "number", "xs:int": "integer", "xs:short": "integer"}


def _field(leaf: dict, types: dict[str, dict], elements: dict[str, dict]) -> dict:
    t = types.get(leaf["type"], {"base": leaf["type"]})
    f: dict = {"name": leaf["name"], "type": TS_TYPES.get(t["base"], "string")}
    c: dict = {}
    if leaf.get("minOccurs", 1) != 0:
        c["required"] = True
    for k in ("maxLength", "minLength"):
        if k in t:
            c[k] = t[k]
    if "length" in t:
        c["minLength"] = c["maxLength"] = t["length"]
    if "enumeration" in t:
        c["enum"] = t["enumeration"]
    if c:
        f["constraints"] = c
    f["gbt:id"] = leaf.get("locID", "")
    f["gbt:type"] = leaf["type"]
    if e := elements.get(leaf.get("locID", "")):
        f["gbt:repr"] = e["repr"]
    return f


def make(parts: dict[str, dict]) -> dict:
    """The Data Package from each part's formats, types and chapter 4 elements."""
    resources_: dict[str, dict] = {}
    for key, p in parts.items():
        for fmt, tree in p["formats"].items():
            for path, rec in _records(tree):
                name = f"gbt{key}.{rec.get('locID') or '-'.join(path)}".lower()
                fields = [_field(c, p["types"], p["elements"]) for c in rec["children"] if "children" not in c]
                if seen := resources_.get(name):
                    # a table that occurs in several places (核心系统 and 财务系统, or two output files)
                    if seen["schema"]["fields"] != fields or seen["title"] != rec["name"]:
                        raise GbtError(f"GB/T {key}: two different tables are {name}")
                    seen["gbt:paths"].append([fmt, *path])
                    continue
                resources_[name] = {
                    "name": name,
                    "title": rec["name"],
                    "type": "table",
                    "gbt:part": key,
                    "gbt:paths": [[fmt, *path]],  # output file, then the elements from its root to the table
                    "schema": {"fields": fields, "missingValues": []},
                }
    return {
        "$schema": PROFILE,
        "name": "gbt24589",
        "title": "GB/T 24589 财经信息技术 会计核算软件数据接口：第2部分、第4部分（元素清单）",
        "description": (
            "Element list of GB/T 24589.2—2010 and GB/T 24589.4—2011 made by normata from the standards' "
            "chapter 4 and Annex A. Not affiliated with the standards' issuers; read the standards for their text."
        ),
        "gbt:parts": {
            k: {
                "standard": PARTS[k].standard,
                "title": PARTS[k].title,
                "namespace": PARTS[k].namespace,
                "formats": p["formats"],
                "types": p["types"],
                "elements": p["elements"],
            }
            for k, p in parts.items()
        },
        "resources": list(resources_.values()),
    }


def dumps(pkg: dict) -> str:
    return json.dumps(pkg, ensure_ascii=False, indent=1) + "\n"


@functools.cache
def pdf_text(pdf: Path) -> str:
    """Every page's text as pdfplumber reads it, each after a `@@PAGE n` line."""
    try:
        import pdfplumber
    except ImportError as e:
        raise GbtError("building the GB/T 24589 element list needs pdfplumber (pip install pdfplumber)") from e
    out = []
    with pdfplumber.open(pdf) as doc:
        for i, page in enumerate(doc.pages, 1):
            out.append(f"@@PAGE {i}\n{page.extract_text() or ''}")
    return "\n".join(out)


def part_from_text(text: str, part: Part) -> tuple[dict, list[str]]:
    """One part's formats, types and elements; and the differences between chapter 4 and Annex A (not errors: the
    schemas are what files are checked against)."""
    schemas = annex_schemas(text, part)
    types = _types(schemas[TYPES_FILE])
    formats = {name: _format(root) for name, root in schemas.items() if name != TYPES_FILE}
    elements = text_elements(text, part)
    notes = []
    for fmt, tree in formats.items():
        for path, leaf in _leaves(tree):
            lid = leaf.get("locID")
            if leaf["type"] not in types:
                raise GbtError(f"{part.standard} {fmt}: {'/'.join(path)} has type {leaf['type']}, not defined")
            e = elements.get(lid or "")
            if e is None:
                notes.append(f"{part.standard} {fmt}: {'/'.join(path)} ({lid}) is not in chapter 4")
            elif e["zh"] != leaf["name"]:
                # 辅助项1编号 … 辅助项30编号 are numbered copies of chapter 4's 辅助项编号
                if re.sub(r"\d+", "", leaf["name"]) == e["zh"]:
                    continue
                notes.append(f"{part.standard} {fmt}: {lid} is {leaf['name']} in Annex A, {e['zh']} in chapter 4")
    return {"formats": formats, "types": types, "elements": elements}, notes


def build(root: Path | None = None) -> tuple[str, list[str]]:
    """The element list, as text, from the cached PDFs; and the notes on chapter 4 against Annex A."""
    parts, notes = {}, []
    for key, part in PARTS.items():
        p, n = part_from_text(pdf_text(sources.path("gbt", key, root)), part)
        parts[key] = p
        notes += n
    return dumps(make(parts)), list(dict.fromkeys(notes))


# --- the shipped list, and what is made from it ----------------------------------------------------------------------


@functools.cache
def package_text() -> str:
    return resources.files("normata.data").joinpath("gbt24589.json").read_text(encoding="utf-8")


@functools.cache
def package() -> dict:
    return json.loads(package_text())


def _part(key: str) -> dict:
    parts = package()["gbt:parts"]
    if key not in parts:
        raise GbtError(f"no GB/T {key} in the element list (have: {', '.join(parts)})")
    return parts[key]


def formats(key: str) -> list[str]:
    return list(_part(key)["formats"])


def _simple_type(parent: etree._Element, t: dict, name: str | None = None) -> None:
    st = etree.SubElement(parent, f"{{{XS}}}simpleType", {"name": name} if name else {})
    r = etree.SubElement(st, f"{{{XS}}}restriction", {"base": t["base"]})
    for k in ("length", "minLength", "maxLength", "totalDigits", "fractionDigits"):
        if k in t:
            etree.SubElement(r, f"{{{XS}}}{k}", {"value": str(t[k])})
    for v in t.get("enumeration", []):
        etree.SubElement(r, f"{{{XS}}}enumeration", {"value": v})


def _element(parent: etree._Element, node: dict, schema: etree._Element, done: set[str]) -> None:
    """Write an element. A global one (as in Annex A, where any of them may be a file's root) is written once at the
    top of the schema and referred to where it occurs."""
    occurs = {k: str(node[k]) for k in ("minOccurs", "maxOccurs") if k in node}
    if node.get("global") and parent is not schema:
        etree.SubElement(parent, f"{{{XS}}}element", {"ref": node["name"], **occurs})
        if node["name"] not in done:
            done.add(node["name"])
            _element(schema, node, schema, done)
        return
    attrs = {"name": node["name"]} if parent is schema else {"name": node["name"], **occurs}
    e = etree.SubElement(parent, f"{{{XS}}}element", attrs)
    ct = etree.SubElement(e, f"{{{XS}}}complexType")
    if "children" in node:
        seq = etree.SubElement(ct, f"{{{XS}}}sequence")
        for c in node["children"]:
            _element(seq, c, schema, done)
        owner = ct
    else:
        sc = etree.SubElement(ct, f"{{{XS}}}simpleContent")
        owner = etree.SubElement(sc, f"{{{XS}}}extension", {"base": node["type"]})
    if "locID" in node:
        etree.SubElement(owner, f"{{{XS}}}attribute", {"ref": "locID", "use": "optional", "fixed": node["locID"]})


def xsd(key: str, fmt: str) -> etree._Element:
    """The schema of one output file of a part, written from the element list: its types, the locID attribute, and
    its elements, global where Annex A's are (so that, as there, a file may hold one table alone). `check` compares
    its facts with Annex A's."""
    p = _part(key)
    if fmt not in p["formats"]:
        raise GbtError(f"GB/T {key} has no output file {fmt} (have: {', '.join(p['formats'])})")
    ns = PARTS[key].namespace
    root = etree.Element(f"{{{XS}}}schema", nsmap={"xs": XS, None: ns})
    root.set("targetNamespace", ns)
    root.set("elementFormDefault", "qualified")
    root.set("attributeFormDefault", "unqualified")
    a = etree.SubElement(root, f"{{{XS}}}attribute", {"name": "locID"})
    _simple_type(a, {"base": "xs:string"})
    for name, t in p["types"].items():
        _simple_type(root, t, name)
    tree = p["formats"][fmt]
    _element(root, tree, root, {tree["name"]})
    return root


def facts(root: etree._Element) -> list[tuple]:
    """What a schema says about the files it accepts, as comparable rows: each element's path, occurrence, locID,
    and for a leaf its type's base and facets."""
    types = _types(root)
    tree = _format(root)
    out = []

    def walk(node: dict, path: tuple[str, ...]):
        path = (*path, node["name"])
        occ = (node.get("minOccurs", 1), node.get("maxOccurs", 1), node.get("locID"))
        if "children" in node:
            out.append((path, occ, None))
            for c in node["children"]:
                walk(c, path)
        else:
            t = types[node["type"]]
            out.append((path, occ, tuple(sorted((k, str(v)) for k, v in t.items()))))

    walk(tree, ())
    return out


@dataclass
class CheckResult:
    differences: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    same_text: bool = True
    examples: int = 0  # Annex B's examples the written schemas accept


def check(root: Path | None = None) -> CheckResult:
    """Compare the shipped list with the PDFs: the same list must be built from them, for every output file the
    schema written from the list must state the same facts as Annex A's, and must accept Annex B's example."""
    res = CheckResult()
    text, res.notes = build(root)
    res.same_text = text == package_text()
    for key, part in PARTS.items():
        schemas = annex_schemas(pdf_text(sources.path("gbt", key, root)), part)
        for fmt, official in schemas.items():
            if fmt == TYPES_FILE:
                continue
            a, b = facts(official), facts(xsd(key, fmt))
            if a != b:
                res.differences.append(f"{part.standard} {fmt}: the written schema differs from Annex A")
        for fmt, doc in annex_examples(pdf_text(sources.path("gbt", key, root)), part).items():
            schema = _schema_for(key, fmt)
            if not schema.validate(doc):
                first = schema.error_log[0]
                res.differences.append(f"{part.standard} Annex B {fmt}: refused by the written schema: {first.message}")
            else:
                res.examples += 1
    return res


# --- checking a file -------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Finding:
    line: int
    message: str


def detect(doc: etree._ElementTree) -> tuple[str, str]:
    """The part and output file a document is in, from its root's namespace and name."""
    q = etree.QName(doc.getroot())
    for key, part in PARTS.items():
        if q.namespace == part.namespace:
            if fmt := _roots(key).get(q.localname):
                return key, fmt
            raise GbtError(f"{part.standard} has no output file whose root is {q.localname}")
    raise GbtError(f"namespace {q.namespace!r} is not that of GB/T 24589.2 or 24589.4")


def _roots(key: str) -> dict[str, str]:
    """The elements a file of a part may have as its root (each output file's root, and its global elements), with
    the output file each is in."""
    out: dict[str, str] = {}

    def walk(node: dict, fmt: str, top: bool) -> None:
        if top or node.get("global"):
            out.setdefault(node["name"], fmt)
        for c in node.get("children", []):
            walk(c, fmt, False)

    for fmt, tree in _part(key)["formats"].items():
        walk(tree, fmt, True)
    return out


@functools.cache
def _schema_for(key: str, fmt: str) -> etree.XMLSchema:
    return etree.XMLSchema(xsd(key, fmt))


def validate(path: Path) -> tuple[str, str, list[Finding]]:
    """Check a file against the schema of its part and output file. Returns the part, the file and lxml's findings."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)
    try:
        doc = etree.parse(str(path), parser)
    except etree.XMLSyntaxError as e:
        raise GbtError(f"{path}: not well-formed XML: {e}") from e
    key, fmt = detect(doc)
    schema = _schema_for(key, fmt)
    schema.validate(doc)
    return key, fmt, [Finding(e.line, e.message) for e in schema.error_log]
