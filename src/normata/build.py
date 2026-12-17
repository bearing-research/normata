"""Rebuild the element list (data/datapackage.json, normata.package) from the standards' PDFs and the official XSDs.

For maintainers: run when CICPA issues or reissues a standard, after recording its files in data/sources.json.
`normata fetch --kind all` downloads the PDFs (checked by hash); this module reads them with poppler's `pdftotext
-layout`, which must be on the PATH.

From each standard it reads chapter 6 (each element's 标识符, 中文名称, 英文名称, 数据类型, 表示, 约束条件, 数据来源;
the 说明 prose is read past and never kept) and chapter 7 (each table's elements in order, and its key table). An
element is defined by the standard whose number its identifier carries; other standards' copies are not used. The
tables are matched in order to the entities of the standard's XSDs, and each must share most of its elements' English
names with its entity.

The standards name a foreign key's target by table caption and Chinese element name ("公共基础-用户", "用户ID"). Each
is resolved to the table in the named standard (else in 0108, which restates 0101 and 0103 tables under the same
names) and to its element (by Chinese name ignoring spaces, else the table's only primary key, else the primary key
whose name matches without its ID/编号/编码 suffix). What cannot be resolved keeps the standard's wording in ref_text
and an empty ref_entity; the validator reports it as not checked.
"""

from __future__ import annotations

import collections
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from normata import package, registry, sources, xsd

# the XSDs issued with each standard, in the order its chapter 7 lists their tables
XSDS = {
    "0101": ("BAS",),
    "0102": ("GL",),
    "0103": ("SALE",),
    "0104": ("BANK",),
    "0105": ("PURCHASE",),
    "0106": ("RECEIVABLE",),
    "0107": ("PAYABLE",),
    "0108": ("ECBAS", "ECSALE", "ECBANK", "ECRC"),
    "0109": ("INVENTORY",),
    "0110": ("PPE",),
    "0111": ("PAYROLL",),
    "0112": ("FUNDSBORROWINGS",),
    "0113": ("TAX",),
    "0114": ("LEASE",),
}
SHORT = {
    "公共基础": "0101",
    "总账": "0102",
    "销售": "0103",
    "银行流水": "0104",
    "采购": "0105",
    "应收": "0106",
    "应付": "0107",
    "电子商务": "0108",
    "风控": "0108",  # 0108 names its risk-control tables so
    "存货": "0109",
    "固定资产": "0110",
    "员工薪酬": "0111",
    "资金及借款": "0112",
    "税项": "0113",
    "租赁": "0114",
}
PK = ("主键", "主/外键", "主键/外键")
FK = ("外键", "主/外键", "主键/外键")
ELEMENT_FIELDS = ["id", "zh", "en", "type", "repr", "constraint", "source", "standard"]
TABLE_FIELDS = [
    "standard",
    "xsd",
    "entity",
    "caption",
    "position",
    "element_id",
    "primary_key",
    "foreign_key",
    "ref_xsd",
    "ref_entity",
    "ref_element_id",
    "ref_text",
]

ATTRS = {
    "标识符": "id",
    "中文名称": "zh",
    "英文名称": "en",
    "说明": "desc",
    "数据类型": "type",
    "表示": "repr",
    "约束条件": "constraint",
    "数据来源": "source",
}
PAGE_JUNK = re.compile(
    r"^\s*(T/CICPA \d{4}—\d{4}\s*)?$|^\s*[IVX]+\s*$|^\s*\d{1,3}\s*$|^\s*\d{1,3}\s+T/CICPA|^\s*T/CICPA \d{4}—\d{4}\s*\d*\s*$"
)
KV = re.compile(r"^\s*(" + "|".join(r"\s*".join(k) for k in ATTRS) + r")\s*[：:]\s*(.*)$")
HEAD = re.compile(r"^\s*(?:\d+(?:\.\d+)+\s+)?([^\sA-Za-z][^\s]*?)\s+([A-Z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+)\s*$")
CAPTION = re.compile(r"^\s*表\s*(\d+)\s+(\S+?)数据结构\s*$")
KEY_CAPTION = re.compile(r"^\s*表\s*\d+\s+\S+标识\s*$")
KEY_ROW = re.compile(r"^\s*(\d+)\s+(.*?)\s+(主键|外键|主/外键|主键/外键)\s+(.+?)(?:\s{2,}(\S+))?\s*$")


class BuildError(RuntimeError):
    """The element list cannot be rebuilt: pdftotext is missing, or a standard does not read as expected."""


@dataclass
class Parsed:
    elements: list[dict]  # chapter 6, each element as the standard prints it (desc read past, not kept)
    tables: list[dict]  # chapter 7: caption, ids in order, keys [{n, zh, kind, ref_el, ref_table}]


def pdf_text(pdf: Path) -> str:
    exe = shutil.which("pdftotext")
    if exe is None:
        raise BuildError("pdftotext (poppler) is not on the PATH")
    try:
        out = subprocess.run([exe, "-layout", str(pdf), "-"], capture_output=True, check=True)
    except subprocess.CalledProcessError as e:
        raise BuildError(f"pdftotext failed on {pdf}: {e.stderr.decode(errors='replace')}") from e
    return out.stdout.decode("utf-8")


def parse(text: str) -> Parsed:
    """Chapters 6 and 7 of one standard, from `pdftotext -layout` output."""
    ls = [ln.replace("\f", "") for ln in text.splitlines()]
    ls = [ln for ln in ls if not ln.strip() or not PAGE_JUNK.match(ln)]  # blank lines end a wrapped key cell
    elements: list[dict] = []
    cur: dict | None = None
    key: str | None = None
    start = len(ls)
    for i, ln in enumerate(ls):
        if "..." in ln:
            continue
        if CAPTION.match(ln) and elements:
            start = i
            break
        m = KV.match(ln)
        if m:
            k = ATTRS[re.sub(r"\s", "", m.group(1))]
            if k == "id":
                if not re.fullmatch(r"\d{9}", m.group(2).strip()):
                    continue  # the attribute list in chapter 4
                cur = {"id": m.group(2).strip()}
                elements.append(cur)
            elif cur is not None:
                cur[k] = m.group(2).strip()
            key = k
            continue
        if HEAD.match(ln) and not ln.strip().startswith(("例", "注")):
            key = None
            continue
        if cur is not None and key in ("desc", "en", "zh") and ln.strip():
            cur[key] += ln.strip()
    for e in elements:
        for k in ATTRS.values():
            e.setdefault(k, "")
        e["en"] = e["en"].replace(" ", "")
        e.pop("desc")
    tables: list[dict] = []
    table: dict | None = None
    mode = None
    for ln in ls[start:]:
        if re.match(r"^\s*附\s*录\s*A", ln) or re.match(r"^\s*<\?xml", ln):
            break
        if m := CAPTION.match(ln):
            table = {"caption": m.group(2), "ids": [], "_key_lines": []}
            tables.append(table)
            mode = "ids"
            continue
        if KEY_CAPTION.match(ln):
            mode = "keys"
            continue
        if table is None:
            continue
        if mode == "ids":
            table["ids"] += re.findall(r"(?<!\d)(\d{9})(?!\d)", ln)
        else:
            table["_key_lines"].append(ln)
    for t in tables:
        t["keys"] = _keys(t.pop("_key_lines"))
        if [k["n"] for k in t["keys"]] != list(range(1, len(t["keys"]) + 1)):
            raise BuildError(f"{t['caption']}: key rows not numbered 1..n: {[k['n'] for k in t['keys']]}")
    return Parsed(elements, tables)


def _cell_lines(span: list[str], kind_at: int, kind_end: int, left: bool) -> list[str]:
    """The text of one column on consecutive lines, until a blank line or a line with text across the 标识 column."""
    out = []
    for ln in span:
        if not ln.strip():
            break
        chunks = [(c.start(), c.end(), c.group()) for c in re.finditer(r"\S+(?: \S+)*", ln)]
        if any(a < kind_end and b > kind_at for a, b, _ in chunks):
            break
        side = [t for a, _, t in chunks if (a < kind_at if left else a >= kind_end)]
        if not side:
            break
        out.append(_squash("".join(side)))
    return out


def _keys(lines: list[str]) -> list[dict]:
    """A key table's rows. A name or a referred-to table too long for its column wraps: pdftotext prints the cell's
    lines around the row's own line, as many above as below (or one more below, on the last row). Text left of the
    标识 column is the name's, text right of it the referred-to table's (the referred-to element is assumed not to
    wrap)."""
    rows: list[tuple[int, re.Match]] = [(i, m) for i, ln in enumerate(lines) if (m := KEY_ROW.match(ln))]
    keys: list[dict] = []
    spilled = {True: 0, False: 0}  # lines below the previous row that belong to it, by side (left: the name)
    for j, (i, m) in enumerate(rows):
        start = rows[j - 1][0] + 1 if j else 0
        end = rows[j + 1][0] if j + 1 < len(rows) else len(lines)
        kind_at, kind_end = m.start(3), m.end(3)
        cells = {True: _squash(m.group(2)), False: m.group(5) or ""}
        spill = {True: 0, False: 0}
        for left, text in cells.items():
            if text:
                continue
            before = _cell_lines(lines[start:i][::-1], kind_at, kind_end, left)[::-1][spilled[left] :]
            after = _cell_lines(lines[i + 1 : end], kind_at, kind_end, left)
            if j + 1 < len(rows):
                after = after[: len(before)]
            cells[left], spill[left] = "".join(before + after), len(after)
        spilled = spill
        keys.append(
            {
                "n": int(m.group(1)),
                "zh": cells[True],
                "kind": m.group(3),
                "ref_el": _squash(m.group(4)),
                "ref_table": cells[False],
            }
        )
    return keys


def _squash(s: str) -> str:
    return re.sub(r"\s", "", s)


def _stem(s: str) -> str:
    return re.sub(r"(ID|编号|编码|代码|号码|号)$", "", _squash(s))


def build(parsed: dict[str, Parsed]) -> tuple[list[dict], list[dict], int]:
    """The element list's rows, its table rows, and the number of foreign keys not resolved."""
    els = {}
    for s, p in parsed.items():
        for e in p.elements:
            if e["id"][:4] == s:
                els[e["id"]] = {**{k: e[k] for k in ELEMENT_FIELDS[:-1]}, "standard": f"T/CICPA {s}"}
    # chapter 7's tables, matched in order to the XSDs' entities
    rows = []
    for s, p in parsed.items():
        ents = [(x, n) for x in XSDS[s] for n in xsd.official(x).order]
        if len(ents) != len(p.tables):
            raise BuildError(f"T/CICPA {s} lists {len(p.tables)} tables; its XSDs have {len(ents)} entities")
        for t, (x, n) in zip(p.tables, ents, strict=True):
            # matched by position only, so check that the table is this entity: most of its elements' English names
            # are the entity's (text and XSD differ in a few names, never in most)
            fields = {f.name.lower() for f in xsd.official(x).entities[n]}
            same = sum(els.get(i, {}).get("en", "").lower() in fields for i in t["ids"])
            if 2 * same < len(t["ids"]):
                raise BuildError(
                    f"T/CICPA {s} {t['caption']}: only {same} of {len(t['ids'])} elements are in {x} {n}; "
                    "chapter 7's tables and the XSDs' entities are not in the same order"
                )
            # a key table names its elements by Chinese name
            keys = {_squash(k["zh"]): k for k in t["keys"]}
            names = {_squash(els.get(i, {}).get("zh", "")) for i in t["ids"]}
            if lost := sorted(set(keys) - names):
                raise BuildError(f"T/CICPA {s} {t['caption']}: key rows name no element of the table: {lost}")
            for pos, i in enumerate(t["ids"], 1):
                k = keys.get(_squash(els.get(i, {}).get("zh", "")), {})
                rows.append(
                    {
                        "standard": f"T/CICPA {s}",
                        "xsd": x,
                        "entity": n,
                        "caption": t["caption"],
                        "position": str(pos),
                        "element_id": i,
                        "key": k.get("kind", ""),
                        "ref_element": k.get("ref_el", ""),
                        "ref_table": k.get("ref_table", ""),
                    }
                )
    ents: dict[tuple[str, str, str, str], list[dict]] = collections.defaultdict(list)
    for r in rows:
        ents[(r["standard"][-4:], r["xsd"], r["entity"], r["caption"])].append(r)
    pks = {k: [r["element_id"] for r in v if r["key"] in PK] for k, v in ents.items()}

    def entity(std: str, part: str, own_xsd: str):
        for s in (std, "0108") if std != "0108" else (std,):
            cands = [k for k in ents if k[0] == s and k[3] in (part + "表", part)]
            cands = cands or [k for k in ents if k[0] == s and part in k[3]]
            if len(cands) > 1:
                cands = [k for k in cands if k[1] == own_xsd] or cands
            if len(cands) == 1:
                return cands[0]
        return None

    def resolve(r: dict):
        std, _, part = r["ref_table"].partition("-")
        s = SHORT.get(std)
        k = entity(s, part, r["xsd"]) if s else None
        if k is None:
            return None, None
        name = _squash(r["ref_element"])
        m = [x["element_id"] for x in ents[k] if _squash(els.get(x["element_id"], {}).get("zh", "")) == name]
        if len(m) != 1:
            m = pks[k] if len(pks[k]) == 1 else [i for i in pks[k] if i in els and _stem(els[i]["zh"]) == _stem(name)]
        return k, (m[0] if len(m) == 1 else None)

    out, unresolved = [], 0
    for r in rows:
        row = {
            "standard": r["standard"],
            "xsd": r["xsd"],
            "entity": r["entity"],
            "caption": r["caption"],
            "position": r["position"],
            "element_id": r["element_id"],
            "primary_key": "1" if r["key"] in PK else "",
            "foreign_key": "1" if r["key"] in FK else "",
            "ref_xsd": "",
            "ref_entity": "",
            "ref_element_id": "",
            "ref_text": "",
        }
        if r["key"] in FK:
            row["ref_text"] = f"{r['ref_table']} / {r['ref_element']}".strip(" /")
            k, el = resolve(r)
            if k is not None and el is not None:
                row.update(ref_xsd=k[1], ref_entity=k[2], ref_element_id=el)
            else:
                unresolved += 1
        out.append(row)
    return sorted(els.values(), key=lambda e: e["id"]), out, unresolved


def run(root: Path | None = None) -> tuple[str, int]:
    """The Data Package descriptor, as text, from the cached PDFs and XSDs; and the unresolved key count."""
    parsed = {s: parse(pdf_text(sources.path("standard", s, root))) for s in XSDS}
    els, columns, unresolved = build(parsed)
    # the registry keeps 约束条件 as a flag, so anything else would be written as 可选 unseen
    odd = sorted({e["constraint"] for e in els} - {"必选", "可选"})
    if odd:
        raise BuildError(f"约束条件 not read: {', '.join(map(repr, odd))}")
    return package.dumps(package.make(registry.from_rows(els, columns))), unresolved
