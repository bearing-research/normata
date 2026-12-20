"""Validate files in the CICPA XML format and report by entity, row and element.

The XSD decides (owner's decision, 17 December 2026). Everything the official XSD requires is checked, while the file
is read element by element, so a file of any size fits in memory: the root and its namespace, the entities' order,
each row's elements (missing, unexpected, repeated, out of order), xsi:nil, and each value's type, length and digits.
A breach is an error. What the standard text adds is a warning: a 必选 element left empty or nil, a value longer or
with more digits than the text's representation allows, a primary key repeated, a foreign key with no row to refer
to among the files given. Column-level differences between text and XSD are listed once, as notes.

Then, unless asked not to, the whole file is validated with lxml against the same XSD (a slice of rows at a time in a
large file, with the same result: see _lxml_log), and the file's XSD verdict is lxml's: an lxml error on a line where normata found none is reported as it stands (code xsd), so a gap in normata's
own checks shows up rather than passing a file the XSD rejects.

Findings are counted in full; each (file, entity, element, code) keeps its first `examples` findings for the report.
"""

from __future__ import annotations

import bisect
import collections
import functools
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass, field
from pathlib import Path

from lxml import etree

from normata import sources, spec, xsd
from normata.policy import DEFAULT, Policy
from normata.values import check_text, check_xsd

XSI = "http://www.w3.org/2001/XMLSchema-instance"
XSI_NIL = f"{{{XSI}}}nil"
XS = "http://www.w3.org/2001/XMLSchema"

ERROR, WARNING, NOTE = "error", "warning", "note"
SLICE = 1000  # rows lxml validates at a time in a large file (see _lxml_log)


@dataclass
class Finding:
    severity: str  # error, warning or note; by the policy, from the basis
    code: str
    message: str
    file: str
    line: int | None = None
    entity: str | None = None
    row: int | None = None  # the row's number among its entity's rows in the file, from 1
    element: str | None = None  # XSD name
    element_id: str | None = None
    value: str | None = None
    key: str | None = None  # the row's primary key, for finding it in the source system
    basis: str | None = None  # xsd or text: what the value breaches; None for notes


@dataclass
class Count:
    rows: int = 0
    errors: collections.Counter = field(default_factory=collections.Counter)  # by code
    warnings: collections.Counter = field(default_factory=collections.Counter)


@dataclass
class FileResult:
    file: str
    format: str | None  # GL, …
    rows: dict[str, int] = field(default_factory=dict)  # by entity
    xsd_valid: bool | None = None  # lxml's verdict, None when not run
    errors: int = 0
    warnings: int = 0


@dataclass
class Report:
    files: list[FileResult] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)  # examples, at most `examples` per group
    notes: list[Finding] = field(default_factory=list)
    counts: dict[tuple[str, str, str], Count] = field(default_factory=dict)  # (file, entity, element)
    policy: Policy = DEFAULT
    errata: bool = False  # checked against normata's errata, not the published standards and XSDs

    @property
    def errors(self) -> int:
        return sum(f.errors for f in self.files)

    @property
    def warnings(self) -> int:
        return sum(f.warnings for f in self.files)

    @property
    def conforms(self) -> bool:
        """No errors under the policy (by default: every file follows its XSD)."""
        return self.errors == 0

    def to_dict(self) -> dict:
        return {
            "conforms": self.conforms,
            "policy": self.policy.describe(),
            "errata": self.errata,
            "errors": self.errors,
            "warnings": self.warnings,
            "files": [asdict(f) for f in self.files],
            "elements": [
                {
                    "file": k[0],
                    "entity": k[1],
                    "element": k[2] or None,
                    "rows": c.rows,
                    "errors": dict(c.errors),
                    "warnings": dict(c.warnings),
                }
                for k, c in self.counts.items()
                if c.errors or c.warnings
            ],
            "findings": [asdict(f) for f in self.findings],
            "notes": [asdict(f) for f in self.notes],
        }


@dataclass
class Value:
    name: str
    text: str
    nil: bool
    line: int


@dataclass
class Row:
    entity: str
    number: int
    line: int
    end_line: int
    values: list[Value]


@dataclass
class _Keys:
    """Primary keys seen, and foreign key values to look up once every file is read."""

    targets: dict[tuple[str, str], set[str]] = field(default_factory=lambda: collections.defaultdict(set))
    pk_seen: dict[tuple[str, str], dict[tuple, int]] = field(default_factory=lambda: collections.defaultdict(dict))
    fk_values: dict[tuple[str, str, str, str, str], dict[str, list[int]]] = field(
        default_factory=lambda: collections.defaultdict(dict)
    )  # (file, entity, field, ref_entity, ref_field) -> value -> [rows, first row, its line]
    present: set[str] = field(default_factory=set)  # entity names with rows in any file


class Validator:
    def __init__(self, examples: int = 20, lxml_check: bool = True, policy: Policy = DEFAULT, use_errata: bool = False):
        self.examples = examples
        self.lxml_check = lxml_check
        self.policy = policy
        self.src = spec.source(use_errata)
        self.report = Report(policy=policy, errata=use_errata)
        self._kept: collections.Counter = collections.Counter()
        self._keys = _Keys()
        self._noted: set[tuple[str, str]] = set()
        self._error_lines: set[int] = set()  # lines of the current file where normata found an XSD error
        self._xsd_found = 0  # XSD breaches normata found, whatever severity the policy gives them

    # -- recording ---------------------------------------------------------------------------------------------------

    def _add(self, res: FileResult, f: Finding, n: int = 1) -> None:
        """Record a finding that occurs n times (n > 1: a foreign key value missing on n rows, f its first).

        Checks create findings as ERROR for a breach of the XSD and WARNING for a breach of the standard's text; that
        is kept as the finding's basis, and the policy sets its severity.
        """
        f.basis = "xsd" if f.severity == ERROR else "text"
        if f.basis == "xsd":
            self._xsd_found += 1
            if f.line is not None:
                self._error_lines.add(f.line)
        f.severity = self.policy.level(f.basis, f.code, f.element_id)
        if f.severity == "ignore":
            return
        k = (f.file, f.entity or "", f.element or "")
        c = self.report.counts.setdefault(k, Count())
        if f.severity == ERROR:
            res.errors += n
            c.errors[f.code] += n
        elif f.severity == WARNING:
            res.warnings += n
            c.warnings[f.code] += n
        g = (*k, f.code)
        self._kept[g] += 1
        if self._kept[g] <= self.examples:
            self.report.findings.append(f)

    def _note(self, f: Finding) -> None:
        self.report.notes.append(f)

    # -- reading -----------------------------------------------------------------------------------------------------

    def _rows(self, path: Path, res: FileResult, schema_for) -> Iterator[tuple[xsd.Schema, Row]]:
        with open(path, "rb") as fh:
            yield from self._parse(fh, path, res, schema_for)

    def _parse(self, fh, path: Path, res: FileResult, schema_for) -> Iterator[tuple[xsd.Schema, Row]]:
        """Each row of the file, after checking the root; schema_for(root_name) gives the XSD."""
        file = str(path)
        numbers: collections.Counter = collections.Counter()
        schema: xsd.Schema | None = None
        last_index = -1
        context = etree.iterparse(
            fh, events=("start", "end"), resolve_entities=False, no_network=True, load_dtd=False, huge_tree=True
        )
        depth = 0
        root_line: int | None = None  # lxml reports text between rows on the root's line
        row: Row | None = None
        try:
            for event, el in context:
                if event == "start":
                    depth += 1
                    if depth == 1:
                        q = etree.QName(el)
                        schema = schema_for(q.localname)
                        if schema is None:
                            self._add(
                                res,
                                Finding(
                                    ERROR,
                                    "root",
                                    f"root element {q.localname} is not a CICPA format "
                                    f"({', '.join(sources.names('xsd'))})",
                                    file,
                                    el.sourceline,
                                ),
                            )
                            return
                        res.format = schema.name
                        root_line = el.sourceline
                        self._attributes(res, el, file, None)
                        if q.namespace != schema.namespace:
                            self._add(
                                res,
                                Finding(
                                    ERROR,
                                    "namespace",
                                    f"namespace {q.namespace!r}, the XSD's is {schema.namespace!r}",
                                    file,
                                    el.sourceline,
                                ),
                            )
                    elif depth == 2 and schema is not None:
                        q = etree.QName(el)
                        name = q.localname
                        numbers[name] += 1
                        row = Row(name, numbers[name], el.sourceline or 0, el.sourceline or 0, [])
                        self._attributes(res, el, file, row)
                        if q.namespace != schema.namespace:
                            self._add(
                                res,
                                Finding(
                                    ERROR,
                                    "namespace",
                                    f"{name} is not in the XSD's namespace",
                                    file,
                                    el.sourceline,
                                    name,
                                    row.number,
                                ),
                            )
                        if name not in schema.entities:
                            self._add(
                                res,
                                Finding(
                                    ERROR,
                                    "unexpected",
                                    f"{name} is not an entity of {schema.name}",
                                    file,
                                    el.sourceline,
                                    name,
                                    row.number,
                                ),
                            )
                        else:
                            idx = schema.order.index(name)
                            if idx < last_index:
                                self._add(
                                    res,
                                    Finding(
                                        ERROR,
                                        "order",
                                        f"{name} after {schema.order[last_index]}: the "
                                        "XSD puts every entity's rows together, in its order",
                                        file,
                                        el.sourceline,
                                        name,
                                        row.number,
                                    ),
                                )
                            last_index = idx  # after a row out of order, the order restarts from it (as lxml does)
                    elif depth == 4 and row is not None:
                        self._add(
                            res,
                            Finding(
                                ERROR, "content", "elements inside a value", file, el.sourceline, row.entity, row.number
                            ),
                        )
                    elif depth == 3 and row is not None and schema is not None:
                        q = etree.QName(el)
                        fld = next((f for f in schema.entities.get(row.entity, ()) if f.name == q.localname), None)
                        self._attributes(res, el, file, row, fld, value=True)
                        if q.namespace != schema.namespace:
                            self._add(
                                res,
                                Finding(
                                    ERROR,
                                    "namespace",
                                    f"{q.localname} is not in the XSD's namespace",
                                    file,
                                    el.sourceline,
                                    row.entity,
                                    row.number,
                                    q.localname,
                                ),
                            )
                    continue
                # end
                if depth == 3 and row is not None:
                    nil = " ".join(el.get(XSI_NIL, "").split()) in ("true", "1")
                    # the element's own character content: comments and processing instructions split it
                    text = (el.text or "") + "".join(c.tail or "" for c in el)
                    row.values.append(Value(etree.QName(el).localname, text, nil, el.sourceline or 0))
                    row.end_line = max(row.end_line, el.sourceline or 0)
                elif depth == 2 and row is not None and schema is not None:
                    self._stray(res, [el.text, *(c.tail for c in el)], file, row.line, row.entity, row.number)
                    if row.entity in schema.entities:
                        yield schema, row
                    # text between rows: the root's own text before the first row, then the tails of the nodes
                    # still kept before this row, read before they are deleted (the last row's at the root's end)
                    parent = el.getparent()
                    stray = [p.tail for p in el.itersiblings(preceding=True)]
                    if parent is not None and sum(numbers.values()) == 1:
                        stray.append(parent.text)
                    self._stray(res, stray, file, root_line, None, None)
                    row = None
                    el.clear(keep_tail=True)
                    while parent is not None and el.getprevious() is not None:
                        del parent[0]
                elif depth == 1 and schema is not None:
                    self._stray(
                        res, [*(c.tail for c in el), *([el.text] if not numbers else [])], file, root_line, None, None
                    )
                depth -= 1
        except etree.XMLSyntaxError as e:
            self._add(res, Finding(ERROR, "syntax", str(e), file, e.lineno))

    def _attributes(
        self, res: FileResult, el, file: str, row: Row | None, fld: xsd.Field | None = None, value: bool = False
    ) -> None:
        """The XSDs declare no attributes. Of the xsi: attributes, schemaLocation and noNamespaceSchemaLocation may
        appear anywhere; xsi:nil only on a value, as an xs:boolean, and only where the element is nillable (checked
        with the value when it is true); xsi:type only on a value whose type is a built-in one without facets, naming
        that same type (normata does not follow type substitution, so any other xsi:type is reported, as lxml
        reports a type not derived from the declared one)."""
        where = etree.QName(el).localname
        entity, number = (row.entity, row.number) if row else (None, None)

        def bad(code: str, msg: str) -> None:
            elem = where if value else None
            self._add(res, Finding(ERROR, code, msg, file, el.sourceline, entity, number, elem))

        for name, val in el.attrib.items():
            q = etree.QName(name)
            if q.namespace != XSI:
                bad("attribute", f"attribute {q.localname} on {where} is not in the XSD")
            elif q.localname in ("schemaLocation", "noNamespaceSchemaLocation"):
                continue
            elif q.localname == "nil":
                v = " ".join(val.split())
                if not value:
                    bad("nil", f"xsi:nil on {where}, which is not nillable")
                elif v not in ("true", "false", "1", "0"):
                    bad("nil", f"xsi:nil={val!r} on {where} is not an xs:boolean")
                elif v in ("false", "0") and fld is not None and not fld.nillable:
                    bad("nil", f"xsi:nil on {where}, which is not nillable")
            elif q.localname == "type" and value and fld is not None and self._same_type(el, val, fld):
                continue
            else:
                bad("attribute", f"xsi:{q.localname} on {where} is not allowed here")

    @staticmethod
    def _same_type(el, val: str, fld: xsd.Field) -> bool:
        """Whether xsi:type names the field's own built-in type, which has no facets."""
        if any(
            x is not None for x in (fld.length, fld.min_length, fld.max_length, fld.total_digits, fld.fraction_digits)
        ):
            return False
        prefix, _, local = val.strip().rpartition(":")
        return el.nsmap.get(prefix or None) == XS and f"xs:{local}" == fld.base

    def _stray(
        self, res: FileResult, texts, file: str, line: int | None, entity: str | None, number: int | None
    ) -> None:
        """Text outside the values: the root and the rows have element-only content in the XSD."""
        if any(t and t.strip(" \t\n\r") for t in texts):
            self._add(res, Finding(ERROR, "content", "text outside the values", file, line, entity, number))

    # -- checking ----------------------------------------------------------------------------------------------------

    def _check_row(self, res: FileResult, sp: spec.EntitySpec, row: Row, file: str) -> None:
        by_name = sp.by_name
        values = {v.name: v for v in row.values}
        key = "/".join(values[k].text.strip() if k in values else "" for k in sp.primary_key) or None

        def add(sev, code, msg, v: Value | None = None, b: spec.Binding | None = None, name=None):
            self._add(
                res,
                Finding(
                    sev,
                    code,
                    msg,
                    file,
                    v.line if v else row.line,
                    row.entity,
                    row.number,
                    name or (v.name if v else None),
                    b.element.id if b and b.element else None,
                    (v.text[:200] if v and not v.nil else None),
                    key,
                ),
            )

        # structure: the XSD's sequence, each element once and in order
        expected = [b.field.name for b in sp.bindings]
        pos = {n: i for i, n in enumerate(expected)}
        seen: set[str] = set()
        pointer = 0
        for v in row.values:
            i = pos.get(v.name)
            if i is None:
                add(ERROR, "unexpected", f"{v.name} is not an element of {row.entity}", v)
                continue
            if v.name in seen:
                add(ERROR, "repeated", f"{v.name} appears more than once", v)
                continue
            seen.add(v.name)
            if i < pointer:
                add(ERROR, "order", f"{v.name} is out of the XSD's order", v)
            else:
                pointer = i + 1
        for n in expected:
            if n not in seen:
                b = by_name[n]
                add(ERROR, "missing", f"{n} is missing" + (" (必选 in the text)" if b.required else ""), None, b, n)

        # values
        for v in row.values:
            b = by_name.get(v.name)
            if b is None:
                continue
            for code, msg in check_xsd(b.field, v.text, v.nil):
                add(ERROR, code, msg, v, b)
            if b.element is not None:
                for code, msg in check_text(b.element.representation, b.required, b.field, v.text, v.nil):
                    add(WARNING, code, msg, v, b)

        # keys
        if sp.primary_key and all(k in values for k in sp.primary_key):
            pk = tuple(values[k].text.strip() for k in sp.primary_key)
            if any(pk):
                first = self._keys.pk_seen[(file, row.entity)].setdefault(pk, row.number)
                if first != row.number:
                    add(
                        WARNING,
                        "duplicate-key",
                        f"primary key {'/'.join(pk)} repeats row {first} (the text's key)",
                        None,
                        None,
                        "/".join(sp.primary_key),
                    )
        for fk in sp.foreign_keys:
            v = values.get(fk.field)
            if v is None or v.nil or not v.text.strip() or fk.ref_entity is None or fk.ref_field is None:
                continue
            fk_seen = self._keys.fk_values[(file, row.entity, fk.field, fk.ref_entity, fk.ref_field)]
            fk_seen.setdefault(v.text.strip(), [0, row.number, v.line])[0] += 1
        for ent, fld in self._targets.get(row.entity, ()):
            v = values.get(fld)
            if v is not None and not v.nil:
                self._keys.targets[(ent, fld)].add(v.text.strip())

    def _notes_for(self, sp: spec.EntitySpec, file: str) -> None:
        if (sp.xsd, sp.entity) in self._noted:
            return
        self._noted.add((sp.xsd, sp.entity))
        for c in spec.conflicts_of(sp.xsd, sp.entity, self.src):
            self._note(
                Finding(
                    NOTE,
                    f"conflict-{c.kind}",
                    f"text: {c.text}; XSD: {c.xsd_says}",
                    file,
                    None,
                    c.entity,
                    None,
                    c.field,
                    c.element_id,
                )
            )
        for fk in sp.foreign_keys:
            if fk.ref_entity is None:
                self._note(
                    Finding(
                        NOTE,
                        "key-unresolved",
                        f"foreign key to {fk.ref_text!r}: the text's reference "
                        "could not be resolved, so it is not checked",
                        file,
                        None,
                        sp.entity,
                        None,
                        fk.field,
                    )
                )

    def validate(self, paths: Iterable[str | Path]) -> Report:
        paths = [Path(p) for p in paths]
        self._targets = self._fk_targets()
        for p in paths:
            self._file(p)
        self._check_foreign_keys()
        return self.report

    def _fk_targets(self) -> dict[str, set[tuple[str, str]]]:
        """For each referred-to entity name, the fields whose values foreign keys look up."""
        out: dict[str, set[tuple[str, str]]] = collections.defaultdict(set)
        for name in sources.names("xsd"):
            for ent in self.src.schema(name).order:
                for fk in spec.entity(name, ent, self.src).foreign_keys:
                    if fk.ref_entity and fk.ref_field:
                        out[fk.ref_entity].add((fk.ref_entity, fk.ref_field))
        return out

    def _file(self, path: Path) -> None:
        res = FileResult(str(path), None)
        self.report.files.append(res)
        self._error_lines = set()
        spans: list[tuple[int, int]] = []
        known = set(sources.names("xsd"))

        def schema_for(root: str) -> xsd.Schema | None:
            return self.src.schema(root) if root in known else None

        for schema, row in self._rows(path, res, schema_for):
            sp = spec.entity(schema.name, row.entity, self.src)
            self._notes_for(sp, str(path))
            res.rows[row.entity] = res.rows.get(row.entity, 0) + 1
            self._keys.present.add(row.entity)
            for b in sp.bindings:
                self.report.counts.setdefault((str(path), row.entity, b.field.name), Count()).rows += 1
            before = self._xsd_found
            self._check_row(res, sp, row, str(path))
            if self._xsd_found > before:
                spans.append((row.line, row.end_line))
        if self.lxml_check and res.format is not None:
            self._lxml(path, res, set(self._error_lines), spans)

    def _lxml(self, path: Path, res: FileResult, error_lines: set[int], spans: list[tuple[int, int]]) -> None:
        schema = self.src.validator(res.format or "")
        try:
            doc = etree.parse(
                str(path), etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=True)
            )
        except etree.XMLSyntaxError:
            res.xsd_valid = False
            return
        res.xsd_valid, log = _lxml_log(schema, doc.getroot(), res.format or "")
        starts = [a for a, _ in spans]  # rows come in file order, so their spans are sorted
        for line, message in log:
            i = bisect.bisect_right(starts, line) - 1
            if line in error_lines or (i >= 0 and line <= spans[i][1]):
                continue
            self._add(res, Finding(ERROR, "xsd", message, str(path), line))

    def _check_foreign_keys(self) -> None:
        by_file = {r.file: r for r in self.report.files}
        unchecked: set[tuple[str, str, str, str]] = set()
        for (file, ent, fld, ref_ent, ref_fld), vals in self._keys.fk_values.items():
            if ref_ent not in self._keys.present:
                unchecked.add((file, ent, fld, ref_ent))
                continue
            have = self._keys.targets.get((ref_ent, ref_fld), set())
            fmt = by_file[file].format
            eid = next(
                (
                    b.element.id
                    for b in (spec.entity(fmt, ent, self.src).bindings if fmt else ())
                    if b.field.name == fld and b.element is not None
                ),
                None,
            )
            for val, (n, row, line) in vals.items():
                if val not in have:
                    self._add(
                        by_file[file],
                        Finding(
                            WARNING,
                            "foreign-key",
                            f"{val} is not a {ref_fld} of any {ref_ent} row in the files given (the text's key)"
                            + (f"; on {n} rows, the first shown" if n > 1 else ""),
                            file,
                            line,
                            ent,
                            row,
                            fld,
                            eid,
                            val,
                        ),
                        n,
                    )
        for file, ent, fld, ref_ent in sorted(unchecked):
            self._note(
                Finding(
                    NOTE,
                    "key-not-checked",
                    f"refers to {ref_ent}, which none of the files given has",
                    file,
                    None,
                    ent,
                    None,
                    fld,
                )
            )


@functools.cache
def _rows_apart(fmt: str) -> bool:
    """Whether a format's rows can be validated a slice at a time with the same verdict and errors as the whole file:
    the XSD's root holds a sequence of row elements each allowed any number of times, and no identity constraint
    (unique, key, keyref) ties one row to another. True of all 17 official XSDs; the errata change neither."""
    tree = etree.fromstring(sources.read("xsd", fmt), xsd.PARSER)
    if tree.find(f".//{{{XS}}}unique") is not None or tree.find(f".//{{{XS}}}key") is not None:
        return False
    if tree.find(f".//{{{XS}}}keyref") is not None:
        return False
    roots = [e for e in tree.findall(f"{{{XS}}}element") if e.get("name") == fmt]
    model = roots[0].find(f"{{{XS}}}complexType/{{{XS}}}sequence") if len(roots) == 1 else None
    if model is None or len(model) == 0:
        return False
    return all(
        p.tag == f"{{{XS}}}element" and p.get("minOccurs") == "0" and p.get("maxOccurs") == "unbounded" for p in model
    )


def _lxml_log(schema: etree.XMLSchema, root: etree._Element, fmt: str) -> tuple[bool, list[tuple[int, str]]]:
    """lxml's verdict on a file and its errors (line, message). libxml2 names each error's node by its path, which
    counts the node's siblings, so a file of n rows with errors in each costs time in n²: 28,160 rows took four
    minutes. Where the rows are independent (_rows_apart), they are validated SLICE at a time: each slice's rows are
    moved under a new root (moved, not copied, so they keep their line numbers past 65,535), with the previous slice's
    last row in front (the last element, past any comment), so an entity out of order across two slices is still
    caught. Each new root carries the file root's line and its text before the first row, so an error on the root
    itself is reported as in the whole file. The row carried over is validated again alone, in front as it was, and
    its errors are taken off the slice's once each, so they are reported once while two rows on one line with the same
    error (a file without line breaks) are still counted apart. The rows are taken out of `root`."""
    rows = list(root)
    if len(rows) <= SLICE or not (fmt in sources.names("xsd") and _rows_apart(fmt)):
        valid = schema.validate(root.getroottree())
        return valid, [(e.line, e.message) for e in schema.error_log]

    def new_root() -> etree._Element:
        part = etree.Element(root.tag, dict(root.attrib), nsmap=root.nsmap)
        part.text = root.text
        if root.sourceline is not None:
            part.sourceline = root.sourceline  # ty: ignore[invalid-assignment]  # settable; the stubs omit it
        return part

    valid, log = True, []
    last_row = -1  # index of the last element (not a comment or processing instruction) before the slice
    for start in range(0, len(rows), SLICE):
        carried = rows[last_row] if last_row >= 0 else None
        part = new_root()
        part.extend(rows[last_row if last_row >= 0 else start : start + SLICE])
        last_row = next(
            (i for i in range(min(start + SLICE, len(rows)) - 1, -1, -1) if isinstance(rows[i].tag, str)), last_row
        )
        valid = schema.validate(part) and valid
        found = [(e.line, e.message) for e in schema.error_log]
        if carried is not None:  # its errors, and the root's, were reported with the slice before
            alone = new_root()
            alone.append(carried)
            schema.validate(alone)
            again = collections.Counter((e.line, e.message) for e in schema.error_log)
            for err in found:
                if again[err] > 0:
                    again[err] -= 1
                else:
                    log.append(err)
        else:
            log += found
    return valid, log


def validate(
    paths: Iterable[str | Path],
    examples: int = 20,
    lxml_check: bool = True,
    policy: Policy = DEFAULT,
    use_errata: bool = False,
) -> Report:
    """Validate files together. use_errata: check against normata's proposed corrections (normata.errata) instead of
    the standards and XSDs as published."""
    return Validator(examples, lxml_check, policy, use_errata).validate(paths)
