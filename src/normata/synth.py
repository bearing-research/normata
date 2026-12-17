"""Synthetic test files: conforming files for any set of formats, and deliberately broken copies with the findings
each must produce.

Conforming files follow the XSD and the standard text both: every element present and in order, 必选 elements
filled, values within the shorter of the two lengths and the fewer of the two digit counts, primary keys unique, and
foreign keys pointing at rows generated in the same set (generate BAS with GL and GL's account numbers are BAS's).
The values are made up and carry no accounting sense: balances do not balance and dates are only in range. They
test software that reads or writes the formats, not audit procedures.

Broken copies change one thing each (an element removed, a value too long, a date that is not a date, a key
repeated, …) and record what normata.validate must report for it, so a validator (normata's or another) can be
checked against them. Every file is made from a seed and is the same on every run.
"""

from __future__ import annotations

import datetime as dt
import functools
import json
import random
import string
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from decimal import Decimal
from pathlib import Path

from lxml import etree

from normata import sources, spec, xmlfile, xsd
from normata.registry import Representation
from normata.values import comparable

ZH = "账户科目凭证客户供应商银行存货资产租赁税项收入成本费用合同订单发票部门员工项目"
YEAR = 2025
XSI_NIL = "{http://www.w3.org/2001/XMLSchema-instance}nil"


@dataclass(frozen=True)
class Expected:
    severity: str
    code: str
    entity: str | None
    row: int | None
    element: str | None


@dataclass(frozen=True)
class Broken:
    file: str
    format: str
    change: str
    expected: tuple[Expected, ...]


def _limits(b: spec.Binding) -> tuple[int | None, int | None, int, int | None, int | None]:
    """(exact length, max length, min length, total digits, fraction digits) satisfying both XSD and text."""
    f = b.field
    r: Representation | None = b.element.representation if b.element else None
    same = r is not None and comparable(r, f)
    exact = f.length if f.length is not None else (r.length if same and r and r.length is not None else None)
    caps = [x for x in (f.max_length, r.max_length if same and r else None) if x is not None]
    total = [x for x in (f.total_digits, r.total_digits if same and r else None) if x is not None]
    frac = [x for x in (f.fraction_digits, r.fraction_digits if same and r else None) if x is not None]
    return (
        exact,
        min(caps) if caps else None,
        f.min_length or 0,
        min(total) if total else None,
        min(frac) if frac else None,
    )


class Generator:
    def __init__(self, seed: int = 0, rows: int = 5, nil_rate: float = 0.2):
        self.rnd = random.Random(seed)
        self.rows = rows
        self.nil_rate = nil_rate

    def _string(self, b: spec.Binding, i: int) -> str:
        exact, cap, low, _, _ = _limits(b)
        name = b.field.name
        if exact is not None:
            if b.element is not None and b.element.representation.kind == "boolean":
                return self.rnd.choice("01")
            if exact == 4 and "Year" in name:
                return str(YEAR)
            return "".join(self.rnd.choice(string.ascii_uppercase) for _ in range(exact))
        n = cap if cap is not None else 40
        base = f"{''.join(c for c in name if c.isupper())[:4]}{i:05d}"
        if n >= 12 and self.rnd.random() < 0.5:
            base += "".join(self.rnd.choice(ZH) for _ in range(min(4, n - len(base))))
        out = base[:n]
        return out if len(out) >= max(low, 1) else out.ljust(max(low, 1), "0")

    def _decimal(self, b: spec.Binding) -> str:
        _, _, _, total, frac = _limits(b)
        frac = 2 if frac is None else min(frac, 2)
        total = 18 if total is None else total
        whole = max(1, min(total - frac, 7))
        v = Decimal(self.rnd.randrange(0, 10**whole)) + Decimal(self.rnd.randrange(0, 10**frac)) / (10**frac)
        if self.rnd.random() < 0.1:
            v = -v
        return str(v.quantize(Decimal(1).scaleb(-frac))) if frac else str(int(v))

    def _key(self, b: spec.Binding, idx: int) -> str | None:
        """A key value for row idx: K and five digits, or digits alone in a decimal, where the column takes it."""
        exact, cap, low, total, _ = _limits(b)
        if b.field.base == "xs:string":
            k = f"K{idx:05d}"
            if exact is not None:
                return f"{idx:0{exact}d}"[-exact:] if exact >= 3 else None
            return k if (cap is None or cap >= len(k)) and len(k) >= low else None
        if b.field.base == "xs:decimal":
            return str(idx + 1)
        return None

    def value(self, b: spec.Binding, i: int) -> str | None:
        f = b.field
        if f.nillable and not b.required and self.rnd.random() < self.nil_rate:
            return None
        day = dt.date(YEAR, 1, 1) + dt.timedelta(days=self.rnd.randrange(365))
        t = dt.time(self.rnd.randrange(24), self.rnd.randrange(60), self.rnd.randrange(60))
        if f.base == "xs:string":
            return self._string(b, i)
        if f.base == "xs:decimal":
            return self._decimal(b)
        if f.base == "xs:boolean":
            return self.rnd.choice(("true", "false"))
        if f.base == "xs:date":
            return day.isoformat()
        if f.base == "xs:time":
            return t.isoformat()
        if f.base == "xs:dateTime":
            return dt.datetime.combine(day, t).isoformat()
        raise ValueError(f.base)

    def generate(self, formats: Iterable[str]) -> dict[str, list[tuple[str, dict[str, str | None]]]]:
        """Rows for each format, keys consistent across the set."""
        formats = [f.upper() for f in formats]
        out: dict[str, list[tuple[str, dict[str, str | None]]]] = {}
        for fmt in formats:
            schema = xsd.official(fmt)
            rows = []
            for ent in schema.order:
                sp = spec.entity(fmt, ent)
                for i in range(1, self.rows + 1):
                    rows.append((ent, {b.field.name: self.value(b, i) for b in sp.bindings}))
            out[fmt] = rows
        # primary keys: one column that is not a foreign key numbered per row, in a form short enough for every
        # column that refers to it; foreign keys: the referred-to column's values in turn, so a key made of foreign
        # keys alone stays unique while there are enough rows to refer to
        for fmt, rows in out.items():
            for idx, (ent, values) in enumerate(rows):
                sp = spec.entity(fmt, ent)
                fk = {k.field for k in sp.foreign_keys}
                own = [k for k in sp.primary_key if k not in fk]
                if own:
                    values[own[0]] = self._key(sp.by_name[own[0]], idx) or values[own[0]]
        # a foreign key may point at a column that is itself filled from another (INV_Product.Product_ID from
        # BAS_Product), so fill until nothing changes
        for _ in range(6):
            targets: dict[tuple[str, str], list[str]] = {}
            for rows in out.values():
                for ent, values in rows:
                    for name, v in values.items():
                        if v:
                            targets.setdefault((ent, name), []).append(v)
            changed = False
            fitting: dict[tuple, list[str]] = {}
            for fmt, rows in out.items():
                turn: dict[tuple[str, str], int] = {}
                for ent, values in rows:
                    sp = spec.entity(fmt, ent)
                    for k in sp.foreign_keys:
                        pool = targets.get((k.ref_entity or "", k.ref_field or ""))
                        if not pool or values.get(k.field) is None:
                            continue
                        exact, cap, _, _, _ = _limits(sp.by_name[k.field])
                        memo = (k.ref_entity, k.ref_field, exact, cap)
                        if memo not in fitting:
                            fitting[memo] = [
                                v for v in pool if (exact is None or len(v) == exact) and (cap is None or len(v) <= cap)
                            ]
                        fits = fitting[memo]
                        new: str | None
                        if fits:
                            i = turn.get((ent, k.field), 0)
                            turn[(ent, k.field)] = i + 1
                            new = fits[i % len(fits)]
                        elif not sp.by_name[k.field].required and sp.by_name[k.field].field.nillable:
                            new = None
                        else:
                            continue
                        if values[k.field] != new:
                            values[k.field] = new
                            changed = True
            if not changed:
                break
        for fmt, rows in out.items():
            # drop a row whose primary key repeats another's (a key made of foreign keys, with too few rows to refer to)
            seen: set[tuple[str, tuple]] = set()
            kept = []
            for ent, values in rows:
                pk = spec.entity(fmt, ent).primary_key
                key = (ent, tuple(values.get(k) for k in pk))
                if pk and key in seen:
                    continue
                seen.add(key)
                kept.append((ent, values))
            out[fmt] = kept
        return out


def generate(formats: Iterable[str], out_dir: str | Path, seed: int = 0, rows: int = 5) -> list[Path]:
    """Write a conforming file per format (DIR/GL.xml, …). Returns the paths."""
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    paths = []
    for fmt, items in Generator(seed, rows).generate(formats).items():
        p = d / f"{fmt}.xml"
        xmlfile.write(p, fmt, items)
        paths.append(p)
    return paths


# -- broken copies ----------------------------------------------------------------------------------------------------

E, W = "error", "warning"


def _entity_rows(root: etree._Element) -> list[etree._Element]:
    return [e for e in root if isinstance(e.tag, str)]


def _child(row: etree._Element, name: str) -> etree._Element:
    for c in row:
        if isinstance(c.tag, str) and etree.QName(c).localname == name:
            return c
    raise KeyError(name)


def _row_number(root: etree._Element, row: etree._Element) -> int:
    name = etree.QName(row).localname
    return [e for e in _entity_rows(root) if etree.QName(e).localname == name].index(row) + 1


@functools.cache
def _key_fields() -> frozenset[tuple[str, str]]:
    """(entity, field) of every primary key, foreign key and foreign key target: changing one would also change
    what the key checks find, so single-value breakages leave them alone."""
    out = set()
    for fmt in sources.names("xsd"):
        for ent in xsd.official(fmt).order:
            sp = spec.entity(fmt, ent)
            out |= {(ent, k) for k in sp.primary_key}
            for k in sp.foreign_keys:
                out.add((ent, k.field))
                if k.ref_entity and k.ref_field:
                    out.add((k.ref_entity, k.ref_field))
    return frozenset(out)


@functools.cache
def _targets() -> frozenset[tuple[str, str]]:
    """(entity, field) that some foreign key refers to."""
    return frozenset(
        (k.ref_entity, k.ref_field)
        for fmt in sources.names("xsd")
        for ent in xsd.official(fmt).order
        for k in spec.entity(fmt, ent).foreign_keys
        if k.ref_entity and k.ref_field
    )


def _breakages(fmt: str, root: etree._Element, rnd: random.Random):
    """Yield (change, expected findings, mutate) for one file; mutate changes a copy of root in place."""
    schema = xsd.official(fmt)
    rows = _entity_rows(root)
    rnd.shuffle(rows)

    keys = _key_fields()

    def pick(pred):
        for row in rows:
            ent = etree.QName(row).localname
            sp = spec.entity(fmt, ent)
            fields = [b for b in sp.bindings if (ent, b.field.name) not in keys and pred(b, sp)]
            if fields:
                return row, ent, rnd.choice(fields), sp
        return None

    def where(row):
        return _row_number(root, row)

    # XSD errors
    if p := pick(lambda b, sp: True):
        row, ent, b, _ = p
        n, name = where(row), b.field.name
        yield f"remove {ent} row {n} {name}", [Expected(E, "missing", ent, n, name)], ("remove", row, name)
    if p := pick(lambda b, sp: True):
        row, ent, b, _ = p
        n, name = where(row), b.field.name
        yield f"repeat {ent} row {n} {name}", [Expected(E, "repeated", ent, n, name)], ("repeat", row, name)
    if p := pick(lambda b, sp: b.field.base not in ("xs:string",)):
        row, ent, b, _ = p
        n, name = where(row), b.field.name
        yield (
            f"{ent} row {n} {name} not a {b.field.base}",
            [Expected(E, "type", ent, n, name)],
            ("text", row, name, "x?"),
        )
    if p := pick(lambda b, sp: b.field.base == "xs:string" and (b.field.max_length or b.field.length)):
        row, ent, b, _ = p
        n, name = where(row), b.field.name
        long = "9" * ((b.field.max_length or b.field.length or 0) + 1)
        exp = [Expected(E, "length", ent, n, name)]
        if b.element is not None and comparable(b.element.representation, b.field):
            r = b.element.representation
            if (r.max_length is not None and len(long) > r.max_length) or (
                r.length is not None and len(long) != r.length
            ):
                exp.append(Expected(W, "length", ent, n, name))
        yield f"{ent} row {n} {name} too long", exp, ("text", row, name, long)
    if p := pick(lambda b, sp: b.field.base == "xs:decimal" and b.field.fraction_digits is not None):
        row, ent, b, _ = p
        n, name = where(row), b.field.name
        v = "1." + "1" * ((b.field.fraction_digits or 0) + 1)
        exp = [Expected(E, "fraction", ent, n, name)]
        if (b.field.total_digits or 99) < len(v) - 1:
            exp.append(Expected(E, "digits", ent, n, name))
        if b.element is not None and comparable(b.element.representation, b.field):
            r = b.element.representation
            if r.fraction_digits is not None and len(v) - 2 > r.fraction_digits:
                exp.append(Expected(W, "fraction", ent, n, name))
            if r.total_digits is not None and len(v) - 1 > r.total_digits:
                exp.append(Expected(W, "digits", ent, n, name))
        yield f"{ent} row {n} {name} too many decimal places", exp, ("text", row, name, v)
    if p := pick(lambda b, sp: not b.field.nillable):
        row, ent, b, _ = p
        n, name = where(row), b.field.name
        exp = [Expected(E, "nil", ent, n, name)]
        if b.required:
            exp.append(Expected(W, "required", ent, n, name))
        yield f"{ent} row {n} {name} nil but not nillable", exp, ("nil", row, name)
    if p := pick(lambda b, sp: True):
        row, ent, b, _ = p
        n = where(row)
        yield (
            f"unknown element in {ent} row {n}",
            [Expected(E, "unexpected", ent, n, "Not_An_Element")],
            (
                "unknown",
                row,
                b.field.name,
            ),
        )
    ents = {etree.QName(r).localname for r in rows}
    if len(ents) > 1:
        first = next(e for e in schema.order if e in ents)
        last = [e for e in schema.order if e in ents][-1]
        # the row after the moved one is now out of the XSD's order
        yield f"the last {last} row moved to the top", [Expected(E, "order", first, 1, None)], ("move", last)
    # text warnings
    if p := pick(
        lambda b, sp: (
            b.required and b.field.base == "xs:string" and not b.field.length and (b.field.min_length or 0) == 0
        )
    ):
        row, ent, b, _ = p
        n, name = where(row), b.field.name
        yield f"{ent} row {n} {name} empty (必选)", [Expected(W, "required", ent, n, name)], ("text", row, name, "")
    if p := pick(
        lambda b, sp: (
            b.field.base == "xs:string"
            and b.element is not None
            and comparable(b.element.representation, b.field)
            and b.element.representation.max_length is not None
            and (b.field.max_length or 10**9) > b.element.representation.max_length
        )
    ):
        row, ent, b, _ = p
        n, name = where(row), b.field.name
        v = "9" * ((b.element.representation.max_length or 0) + 1) if b.element else ""
        yield (
            f"{ent} row {n} {name} longer than the text allows",
            [Expected(W, "length", ent, n, name)],
            (
                "text",
                row,
                name,
                v,
            ),
        )
    counts: dict[str, int] = {}
    for r in _entity_rows(root):
        counts[etree.QName(r).localname] = counts.get(etree.QName(r).localname, 0) + 1
    for row in rows:
        ent = etree.QName(row).localname
        sp = spec.entity(fmt, ent)
        if (
            sp.primary_key
            and counts[ent] > 1
            and not any((ent, k) in _targets() for k in sp.primary_key)
            and all((_child(row, k).text or "").strip() and not _child(row, k).get(XSI_NIL) for k in sp.primary_key)
        ):
            others = [r for r in _entity_rows(root) if etree.QName(r).localname == ent and r is not row]
            n = where(others[0])
            yield (
                f"{ent} row {n} repeats row {where(row)}'s key",
                [Expected(W, "duplicate-key", ent, max(n, where(row)), "/".join(sp.primary_key))],
                ("dupkey", row, others[0], sp.primary_key),
            )
            break
    for row in rows:
        ent = etree.QName(row).localname
        sp = spec.entity(fmt, ent)
        fks = [k for k in sp.foreign_keys if k.ref_entity and k.ref_entity in counts]
        fks = [k for k in fks if not _child(row, k.field).get(XSI_NIL) and (_child(row, k.field).text or "").strip()]
        fks = [
            k for k in fks if (sp.by_name[k.field].field.max_length or 99) >= 6 and not sp.by_name[k.field].field.length
        ]
        if fks:
            k = rnd.choice(fks)
            n = where(row)
            yield (
                f"{ent} row {n} {k.field} refers to no {k.ref_entity}",
                [Expected(W, "foreign-key", ent, n, k.field)],
                (
                    "text",
                    row,
                    k.field,
                    "ZZNONE",
                ),
            )
            break


def _apply(root: etree._Element, op: tuple) -> None:
    kind = op[0]
    if kind == "remove":
        c = _child(op[1], op[2])
        op[1].remove(c)
    elif kind == "repeat":
        c = _child(op[1], op[2])
        c.addnext(etree.fromstring(etree.tostring(c)))
    elif kind == "text":
        c = _child(op[1], op[2])
        c.attrib.pop(XSI_NIL, None)
        c.text = op[3]
    elif kind == "nil":
        c = _child(op[1], op[2])
        c.text = None
        c.set(XSI_NIL, "true")
    elif kind == "unknown":
        c = _child(op[1], op[2])
        c.addnext(etree.Element(f"{{{etree.QName(op[1]).namespace}}}Not_An_Element"))
    elif kind == "move":
        rows = [r for r in _entity_rows(root) if etree.QName(r).localname == op[1]]
        r = rows[-1]
        root.remove(r)
        root.insert(0, r)
    elif kind == "dupkey":
        _, row, other, keys = op
        for k in keys:
            src, dst = _child(row, k), _child(other, k)
            dst.text = src.text
            if src.get(XSI_NIL):
                dst.set(XSI_NIL, src.get(XSI_NIL) or "true")
            else:
                dst.attrib.pop(XSI_NIL, None)


def break_files(xml_paths: Iterable[str | Path], out_dir: str | Path, seed: int = 0) -> list[Broken]:
    """Broken copies of each file (one change each) and manifest.json listing what each must produce."""
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    out: list[Broken] = []
    rnd = random.Random(seed)
    for path in xml_paths:
        data = Path(path).read_bytes()
        root = etree.fromstring(data)
        fmt = etree.QName(root).localname
        for i, (change, expected, op) in enumerate(_breakages(fmt, root, rnd)):
            copy = etree.fromstring(data)
            # the op names elements of `root`; find the same elements in the copy by position
            index = {e: n for n, e in enumerate(root.iter())}
            nodes = list(copy.iter())
            op = tuple(nodes[index[x]] if isinstance(x, etree._Element) else x for x in op)
            _apply(copy, op)
            name = f"{fmt}-{i + 1:02d}.xml"
            (d / name).write_bytes(etree.tostring(copy, xml_declaration=True, encoding="UTF-8"))
            out.append(Broken(name, fmt, change, tuple(expected)))
    manifest = [asdict(b) for b in out]
    (d / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out
