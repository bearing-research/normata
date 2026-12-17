"""Build src/normata/data/{elements,tables}.csv from the element list parsed out of the standards (tools/registry/).

Input: the elements.csv and tables.csv that tools/registry/compare.py writes (one row per element definition; one row per
table column with its key). Output: the same, with the description prose left out and each foreign key resolved to
the entity and element it refers to. The standards name a key's target by the table's caption and the element's
Chinese name ("公共基础-用户", "用户ID"); this script finds that table (in the named standard, else in 0108, which
restates 0101 and 0103 tables under the same names) and that element (by Chinese name ignoring spaces, else the
table's only primary key, else the primary key whose name matches without its ID/编号/编码 suffix). What cannot be
resolved keeps the standard's own wording in ref_text and an empty ref_entity; the validator reports it as unchecked.

    uv run python tools/build_registry.py ELEMENTS.csv TABLES.csv
"""

import collections
import csv
import re
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "src" / "normata" / "data"
SHORT = {
    "公共基础": "0101",
    "总账": "0102",
    "销售": "0103",
    "银行流水": "0104",
    "采购": "0105",
    "应收": "0106",
    "应付": "0107",
    "电子商务": "0108",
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


def squash(s: str) -> str:
    return re.sub(r"\s", "", s)


def stem(s: str) -> str:
    return re.sub(r"(ID|编号|编码|代码|号码|号)$", "", squash(s))


def main(elements_csv: str, tables_csv: str) -> None:
    with open(elements_csv, encoding="utf-8") as f:
        els = {r["id"]: r for r in csv.DictReader(f)}
    with open(tables_csv, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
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
        name = squash(r["ref_element"])
        m = [x["element_id"] for x in ents[k] if squash(els.get(x["element_id"], {}).get("zh", "")) == name]
        if len(m) != 1:
            m = pks[k] if len(pks[k]) == 1 else [i for i in pks[k] if stem(els[i]["zh"]) == stem(name)]
        return k, (m[0] if len(m) == 1 else None)

    out, unresolved = [], 0
    for r in rows:
        if r["standard"] == "standard":
            continue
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
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "elements.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, ELEMENT_FIELDS, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(sorted(els.values(), key=lambda e: e["id"]))
    with open(OUT / "tables.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, TABLE_FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(out)
    print(f"{len(els)} elements, {len(out)} table columns, {unresolved} foreign keys not resolved")


if __name__ == "__main__":
    main(*sys.argv[1:3])
