"""A validation report as text, JSON or CSV."""

from __future__ import annotations

import csv
import io
import json
from dataclasses import asdict, fields

from normata.validate import Finding, Report

FINDING_FIELDS = [f.name for f in fields(Finding)]


def as_json(r: Report) -> str:
    return json.dumps(r.to_dict(), ensure_ascii=False, indent=2)


def as_csv(r: Report) -> str:
    """Every kept finding and note, one per line."""
    out = io.StringIO()
    w = csv.DictWriter(out, FINDING_FIELDS, lineterminator="\n")
    w.writeheader()
    for f in [*r.findings, *r.notes]:
        w.writerow(asdict(f))
    return out.getvalue()


def _where(f: Finding) -> str:
    parts = [f.entity or "", f"row {f.row}" if f.row else "", f.element or "", f"line {f.line}" if f.line else ""]
    return " ".join(p for p in parts if p)


def _rule(r: Report) -> str:
    p = r.policy
    rule = {"xsd": "the XSD decides, the text warns", "text": "the text decides, the XSD warns", "both": "both decide"}
    extra = ", ".join(f"{k}={v}" for k, v in p.overrides.items())
    return rule[p.decides] + (f"; {extra}" if extra else "") + ("; with normata's errata" if r.errata else "")


def as_text(r: Report, notes: bool = False) -> str:
    lines = []
    verdict = "CONFORMS" if r.conforms else "DOES NOT CONFORM"
    lines.append(f"{verdict}: {r.errors} errors, {r.warnings} warnings ({_rule(r)})")
    for f in r.files:
        rows = sum(f.rows.values())
        lxml = {True: "valid", False: "invalid", None: "not run"}[f.xsd_valid]
        lines.append(
            f"  {f.file}: {f.format or '?'}, {rows} rows, {f.errors} errors, {f.warnings} warnings, lxml {lxml}"
        )
    flagged = [(k, c) for k, c in r.counts.items() if c.errors or c.warnings]
    if flagged:
        lines.append("")
        lines.append("By element (rows checked; errors and warnings by code):")
        many = len(r.files) > 1
        for (file, entity, element), c in flagged:
            e = ", ".join(f"{k} {v}" for k, v in sorted(c.errors.items()))
            w = ", ".join(f"{k} {v}" for k, v in sorted(c.warnings.items()))
            counts = "; ".join(x for x in (f"errors: {e}" if e else "", f"warnings: {w}" if w else "") if x)
            name = f"{entity}.{element}" if element else (entity or "(file)")
            if many:
                name = f"{file}: {name}"
            lines.append(f"  {name} ({c.rows} rows): {counts}")
    if r.findings:
        lines.append("")
        lines.append("Examples:")
        for f in r.findings:
            val = f" value={f.value!r}" if f.value else ""
            key = f" key={f.key}" if f.key else ""
            lines.append(f"  {f.severity:7} {f.basis or '':4} {f.code:14} {_where(f)}: {f.message}{val}{key}")
    if notes and r.notes:
        lines.append("")
        lines.append("Notes (where the standard text and the XSD differ, and keys not checked):")
        for f in r.notes:
            lines.append(f"  {f.code:24} {_where(f)}: {f.message}")
    elif r.notes:
        lines.append("")
        lines.append(f"{len(r.notes)} notes (text-versus-XSD differences, keys not checked): --notes to list them")
    return "\n".join(lines) + "\n"
