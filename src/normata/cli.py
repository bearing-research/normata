"""normata: read, validate, write and convert files in the CICPA audit data formats (T/CICPA 0101–0114)."""

from __future__ import annotations

import csv
import io
import json
import sys
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer

from normata import build, crosswalk, gbt, policy, registry, report, sources, spec, validate, xsd

app = typer.Typer(no_args_is_help=True, add_completion=False, help=__doc__)


class Output(StrEnum):
    text = "text"
    json = "json"
    csv = "csv"


class Kind(StrEnum):
    xsd = "xsd"
    example = "example"
    standard = "standard"
    gbt = "gbt"
    all = "all"


def _fail(msg: str, code: int = 2) -> None:
    typer.echo(f"normata: {msg}", err=True)
    raise typer.Exit(code)


def _write(text: str, output: Path | None) -> None:
    if output is None:
        sys.stdout.write(text)
    else:
        output.write_text(text, encoding="utf-8")


@app.command()
def fetch(
    kind: Annotated[
        Kind | None,
        typer.Option(
            help=(
                "Which official files to fetch (default: XSDs and examples; standard: the PDFs; gbt: the GB/T 24589.2 "
                "and .4 PDFs, from another server; all: every CICPA file)"
            )
        ),
    ] = None,
    from_dir: Annotated[
        Path | None, typer.Option("--from", help="Take the files from this directory instead of cicpa.org.cn")
    ] = None,
) -> None:
    """Download the official files, check their SHA-256 and keep them in the cache."""
    kinds = {None: ("xsd", "example"), Kind.all: sources.CICPA_KINDS}.get(kind) or (str(kind),)
    try:
        written = sources.fetch(kinds, from_dir)
    except sources.SourceError as e:
        _fail(str(e))
    typer.echo(f"{len(written)} files written to {sources.cache_dir()}" if written else "cache already complete")


@app.command("validate")
def validate_cmd(
    files: Annotated[
        list[Path], typer.Argument(help="XML files in a CICPA format; foreign keys are checked across them")
    ],
    output_format: Annotated[Output, typer.Option("--format", "-f")] = Output.text,
    output: Annotated[Path | None, typer.Option("--output", "-o", help="Write the report here")] = None,
    examples: Annotated[int, typer.Option(help="Findings kept per entity, element and code")] = 20,
    lxml: Annotated[bool, typer.Option(help="Also validate each whole file with lxml against the XSD")] = True,
    notes: Annotated[bool, typer.Option(help="List the text-versus-XSD notes in the text report")] = False,
    decides: Annotated[
        str, typer.Option(help="Which source's breaches are errors: xsd, text or both (the others are warnings)")
    ] = "xsd",
    level: Annotated[
        list[str] | None,
        typer.Option(
            "--set",
            help="Override a severity: KEY=error|warning|ignore, KEY being id:code, an element id, a code, xsd or text",
        ),
    ] = None,
    errata: Annotated[
        bool,
        typer.Option("--errata", help="Use normata's proposed corrections to the standards and XSDs (not CICPA's)"),
    ] = False,
) -> None:
    """Check files against the official XSD and the standard text. Exit 1 if any error.

    By default a breach of the XSD is an error and a breach of the text a warning; --decides and --set change that.
    """
    for f in files:
        if not f.is_file():
            _fail(f"{f}: no such file")
    try:
        rule = policy.Policy.parse(decides, level or [])
    except policy.PolicyError as e:
        _fail(str(e))
    try:
        r = validate.validate(files, examples=examples, lxml_check=lxml, policy=rule, use_errata=errata)
    except sources.SourceError as e:
        _fail(str(e))
    text = {
        Output.text: lambda: report.as_text(r, notes),
        Output.json: lambda: report.as_json(r),
        Output.csv: lambda: report.as_csv(r),
    }[output_format]()
    _write(text, output)
    if not r.conforms:
        raise typer.Exit(1)


@app.command()
def conflicts(
    formats: Annotated[list[str] | None, typer.Argument(help="File formats (GL, BAS, …); all if none")] = None,
    output_format: Annotated[Output, typer.Option("--format", "-f")] = Output.text,
    errata: Annotated[
        bool,
        typer.Option("--errata", help="Use normata's proposed corrections to the standards and XSDs (not CICPA's)"),
    ] = False,
) -> None:
    """List where the standards' text and their XSDs disagree (names, 必选 versus nillable, types, lengths); with
    --errata, what remains after normata's proposed corrections."""
    names = [n.upper() for n in formats] if formats else sources.names("xsd")
    try:
        rows = [c for n in names for c in spec.conflicts(n, spec.source(errata))]
    except sources.SourceError as e:
        _fail(str(e))
    if output_format == Output.csv:
        out = io.StringIO()
        w = csv.writer(out, lineterminator="\n")
        w.writerow(["xsd", "entity", "field", "element_id", "kind", "text", "xsd_says"])
        for c in rows:
            w.writerow([c.xsd, c.entity, c.field or "", c.element_id or "", c.kind, c.text, c.xsd_says])
        sys.stdout.write(out.getvalue())
    elif output_format == Output.json:
        import json

        sys.stdout.write(json.dumps([c.__dict__ for c in rows], ensure_ascii=False, indent=2) + "\n")
    else:
        for c in rows:
            typer.echo(
                f"{c.xsd} {c.entity}.{c.field or '-'} [{c.element_id or '-'}] {c.kind}: "
                f"text {c.text} / XSD {c.xsd_says}"
            )
        typer.echo(f"{len(rows)} differences")


@app.command()
def show(
    what: Annotated[str, typer.Argument(help="An element id (010107001), an English name, or a format (GL) or entity")],
) -> None:
    """Show an element, an entity's columns or a format's entities, from the element list and (if fetched) the XSD."""
    reg = registry.load()
    if what in reg.elements:
        e = reg.elements[what]
        typer.echo(f"{e.id} {e.zh} {e.en}: {e.type} {e.repr}, {e.constraint_text}, {e.source}, {e.standard}")
        for t in reg.tables.values():
            if any(c.element_id == what for c in t.columns):
                typer.echo(f"  in {t.xsd} {t.entity} ({t.caption})")
        return
    by_en = [e for e in reg.elements.values() if e.en.lower() == what.lower()]
    if by_en:
        for e in by_en:
            typer.echo(f"{e.id} {e.zh} {e.en}: {e.type} {e.repr}, {e.constraint_text}, {e.standard}")
        return
    if what.upper() in reg.xsds():
        for (x, ent), t in reg.tables.items():
            if x == what.upper():
                typer.echo(f"{ent} ({t.caption}, {t.standard}): {len(t.columns)} columns")
        return
    tables = [t for t in reg.tables.values() if t.entity == what]
    if not tables:
        _fail(f"nothing named {what}")
    for t in tables:
        typer.echo(f"{t.xsd} {t.entity} ({t.caption}, {t.standard})")
        try:
            sp = spec.entity(t.xsd, t.entity)
        except sources.SourceError:
            for c in t.columns:
                e = reg.elements.get(c.element_id)
                typer.echo(f"  {c.position:3} {c.element_id} {e.en if e else '?'}{' PK' if c.primary_key else ''}")
            continue
        for b in sp.bindings:
            f, e = b.field, b.element
            flags = " PK" if f.name in sp.primary_key else ""
            fk = next((k for k in sp.foreign_keys if k.field == f.name), None)
            if fk:
                flags += f" FK→{fk.ref_entity}.{fk.ref_field}" if fk.ref_entity else f" FK→({fk.ref_text})"
            text = f"{e.id} {e.zh} {e.repr} {'必选' if b.required else '可选'}" if e else "(not in the text)"
            typer.echo(f"  {f.name}: {xsd_type(f)}{' nillable' if f.nillable else ''} | {text}{flags}")


@app.command("to-parquet")
def to_parquet_cmd(
    file: Annotated[Path, typer.Argument(help="An XML file in a CICPA format (validate it first)")],
    out_dir: Annotated[Path, typer.Option("--output", "-o", help="Directory for <entity>.parquet files")],
) -> None:
    """Write each entity of an XML file as a typed Parquet file (needs normata[parquet])."""
    from normata import parquet, xmlfile

    try:
        counts = parquet.to_parquet(file, out_dir)
    except (parquet.ConversionError, xmlfile.ReadError, sources.SourceError, OSError) as e:
        _fail(str(e))
    for e, n in counts.items():
        typer.echo(f"{out_dir / (e + '.parquet')}: {n} rows")


@app.command("from-parquet")
def from_parquet_cmd(
    in_dir: Annotated[Path, typer.Argument(help="A directory of <entity>.parquet files")],
    format_name: Annotated[str, typer.Option("--format", help="The CICPA format to write (GL, BAS, …)")],
    output: Annotated[Path, typer.Option("--output", "-o", help="The XML file to write")],
) -> None:
    """Write Parquet files made by to-parquet (or alike) back as one XML file (needs normata[parquet])."""
    from normata import parquet, xmlfile

    try:
        n = parquet.from_parquet(in_dir, format_name, output)
    except (parquet.ConversionError, xmlfile.WriteError, sources.SourceError, OSError) as e:
        _fail(str(e))
    typer.echo(f"{output}: {n} rows")


@app.command()
def synth(
    formats: Annotated[
        list[str] | None, typer.Argument(help="Formats to generate together (GL BAS …); all if none")
    ] = None,
    out_dir: Annotated[Path, typer.Option("--output", "-o", help="Directory for the files")] = Path("synth"),
    rows: Annotated[int, typer.Option(help="Rows per entity")] = 5,
    seed: Annotated[int, typer.Option(help="The same seed makes the same files")] = 0,
    broken: Annotated[bool, typer.Option(help="Also write broken copies and broken/manifest.json")] = False,
) -> None:
    """Write synthetic files that conform (made-up values, keys consistent across the set), and broken copies."""
    from normata import synth as synth_mod

    names = [f.upper() for f in formats] if formats else sources.names("xsd")
    unknown = [n for n in names if n not in sources.names("xsd")]
    if unknown:
        _fail(f"not a CICPA format: {', '.join(unknown)}")
    if rows < 1:
        _fail("--rows must be at least 1")
    try:
        paths = synth_mod.generate(names, out_dir, seed=seed, rows=rows)
        typer.echo(f"{len(paths)} conforming files in {out_dir}")
        if broken:
            b = synth_mod.break_files(paths, out_dir / "broken", seed=seed)
            typer.echo(f"{len(b)} broken files in {out_dir / 'broken'}, expected findings in manifest.json")
    except (sources.SourceError, OSError) as e:
        _fail(str(e))


@app.command()
def convert(
    mapping_file: Annotated[Path, typer.Argument(help="A mapping (JSON); `normata mapping-schema` describes it")],
    files: Annotated[list[Path], typer.Argument(help="The spreadsheets (.xlsx .xls .xlsb .ods .csv)")],
    output: Annotated[Path, typer.Option("--output", "-o", help="The XML file to write")],
    lineage: Annotated[Path | None, typer.Option(help="Write each row's source cells here (CSV)")] = None,
    force: Annotated[bool, typer.Option(help="Write the file even if some cells could not be read")] = False,
) -> None:
    """Convert spreadsheets to a CICPA XML file by a mapping, then validate it (needs normata[convert])."""
    from pydantic import ValidationError

    from normata import xmlfile
    from normata.convert import apply, mapping, workbook

    try:
        m = mapping.load(mapping_file)
        res = apply.convert(m, files)
    except (ValidationError, apply.MappingError, workbook.UnreadableWorkbook, sources.SourceError, OSError) as e:
        _fail(str(e))
    typer.echo(f"{len(res.rows)} rows read, {len(res.skipped)} rows skipped, {len(res.issues)} cells not read")
    for n in res.notes:
        typer.echo(f"  {n}")
    for i in res.issues[:50]:
        typer.echo(f"  {i.ref} {i.entity}.{i.element}: {i.message}")
    if len(res.issues) > 50:
        typer.echo(f"  … {len(res.issues) - 50} more")
    if res.issues and not force:
        _fail("nothing written: correct the mapping or the cells, or use --force", 1)
    try:
        apply.write(res, output)
    except (xmlfile.WriteError, OSError) as e:
        _fail(str(e))
    if lineage is not None:
        with open(lineage, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(["entity", "row", "source"])
            w.writerows(res.lineage)
    r = validate.validate([output])
    typer.echo(f"{output}: " + report.as_text(r).splitlines()[0])
    if not r.conforms:
        raise typer.Exit(1)


@app.command("mapping-schema")
def mapping_schema() -> None:
    """Print the JSON Schema of a conversion mapping."""
    from normata.convert import mapping

    sys.stdout.write(mapping.json_schema() + "\n")


@app.command()
def sheets(
    file: Annotated[Path, typer.Argument(help="A spreadsheet")],
    rows: Annotated[int, typer.Option(help="Rows shown per sheet")] = 8,
) -> None:
    """Show each sheet's first rows with column letters, to help write a mapping (needs normata[convert])."""
    from normata.convert import workbook

    try:
        book = workbook.read(str(file))
    except workbook.UnreadableWorkbook as e:
        _fail(str(e))
    for s in book.sheets:
        typer.echo(f"== {s.name} ({s.height} rows, {s.width} columns)")
        typer.echo("      " + " | ".join(workbook.col_letter(i) for i in range(s.width)))
        for r in range(1, min(rows, s.height) + 1):
            cells = ["" if v is None else str(v) for v in s.rows[r - 1]]
            typer.echo(f"{r:5} " + " | ".join(cells))


def xsd_type(f: xsd.Field) -> str:
    facets = [
        f"{k}={v}"
        for k, v in (
            ("length", f.length),
            ("max", f.max_length),
            ("digits", f.total_digits),
            ("fraction", f.fraction_digits),
        )
        if v is not None
    ]
    return f.base + (f"[{','.join(facets)}]" if facets else "")


@app.command("export")
def export_cmd(
    output: Annotated[Path, typer.Option("--output", "-o", help="Directory to write into")],
    formats: Annotated[list[str] | None, typer.Argument(help="Formats (GL, BAS, …); default: all 17")] = None,
    errata: Annotated[
        bool,
        typer.Option("--errata", help="Use normata's proposed corrections to the standards and XSDs (not CICPA's)"),
    ] = False,
) -> None:
    """Write the schemas generated from the element list: datapackage.json, xsd/GL.xsd, json-schema/GL/<entity>.json and,
    with normata[parquet] installed, GL/<entity>.parquet (no rows: its schema), where the package's resources point."""
    from normata import export, package

    names = [f.upper() for f in formats] if formats else package.formats()
    unknown = [n for n in names if n not in package.formats()]
    if unknown:
        _fail(f"unknown format {', '.join(unknown)}; formats: {', '.join(package.formats())}")
    try:
        import pyarrow.parquet as pq
    except ImportError:
        pq = None
    text = registry.package_text()
    if errata:
        try:  # the errata package is made from the official XSDs, which must be in the cache
            text = package.dumps(package.descriptor(True))
        except sources.SourceError as e:
            _fail(str(e))
    output.mkdir(parents=True, exist_ok=True)
    (output / "datapackage.json").write_text(text, encoding="utf-8")
    for n in names:
        (output / "xsd").mkdir(exist_ok=True)
        (output / "xsd" / f"{n}.xsd").write_bytes(export.xsd_bytes(n, errata))
        for ent in package.schema(n, errata).order:
            js = output / "json-schema" / n / f"{ent}.json"
            js.parent.mkdir(parents=True, exist_ok=True)
            js.write_text(
                json.dumps(export.json_schema(n, ent, errata), ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
            )
            if pq is not None:
                pf = output / n / f"{ent}.parquet"  # the resource's path in datapackage.json
                pf.parent.mkdir(parents=True, exist_ok=True)
                schema = export.arrow_schema(n, ent, errata)
                pq.write_table(schema.empty_table(), pf)
    typer.echo(f"{len(names)} formats written to {output}" + ("" if pq else " (no Parquet: pyarrow not installed)"))


@app.command("build")
def build_cmd(
    output: Annotated[Path | None, typer.Option("--output", "-o", help="Write datapackage.json here")] = None,
    check: Annotated[
        bool, typer.Option(help="Compare with the package this normata ships; exit 1 if different")
    ] = False,
) -> None:
    """Rebuild the element list (a Data Package) from the standards' PDFs and the XSDs (maintainers; needs `normata
    fetch --kind all` and poppler's pdftotext)."""
    if output is None and not check:
        _fail("give --output FILE, --check, or both")
    try:
        text, unresolved = build.run()
    except (build.BuildError, sources.SourceError) as e:
        _fail(str(e))
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text, encoding="utf-8")
    d = json.loads(text)
    typer.echo(
        f"{len(d['cicpa:elements'])} elements, {len(d['resources'])} resources, {unresolved} foreign keys not resolved"
    )
    if check:
        if registry.package_text() != text:
            _fail("differs from the shipped package", 1)
        typer.echo("same as the shipped package")


@app.command("crosswalk")
def crosswalk_cmd(
    name: Annotated[
        str,
        typer.Argument(
            help="Which crosswalk (AICPA Audit Data Standards): ads-base, ads-gl, ads-o2c, ads-p2p (July 2015),"
            " ads-inventory (March 2017) or ads-fa (December 2017)"
        ),
    ],
    unmapped: Annotated[
        bool, typer.Option(help="List instead the CICPA fields of the tables it reaches that nothing maps to")
    ] = False,
    mapping: Annotated[
        Path | None,
        typer.Option(help="Write instead, into this folder, a convert mapping per CICPA format for the ADS flat files"),
    ] = None,
) -> None:
    """Print a crosswalk from another standard's fields to CICPA's, tab-separated."""
    try:
        problems = crosswalk.check(name)
        rows = crosswalk.rows(name)
    except crosswalk.CrosswalkError as e:
        _fail(str(e))
    if problems:
        _fail("\n".join(problems), 1)
    if mapping is not None:
        maps, notes = crosswalk.mappings(name)
        mapping.mkdir(parents=True, exist_ok=True)
        for fmt, m in maps.items():
            (mapping / f"{name}-{fmt}.json").write_text(
                json.dumps(m, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
            )
        for n in notes:
            typer.echo(n)
        typer.echo(f"{len(maps)} mappings written to {mapping} ({', '.join(maps)}); partial matches are left out")
        return
    if unmapped:
        for r, f in crosswalk.unmapped(name):
            typer.echo(f"{r}\t{f}")
        return
    typer.echo("table\tposition\tfield\tlevel\trelation\tcicpa\tnote")
    for row in rows:
        to = ", ".join(f"{r}.{c}" for r, c in row.cicpa)
        typer.echo(f"{row.table}\t{row.position}\t{row.name}\t{row.level}\t{row.relation}\t{to}\t{row.note}")


gbt_app = typer.Typer(
    no_args_is_help=True,
    help="GB/T 24589.2—2010 (行政事业单位) and 24589.4—2011 (商业银行): check files, write their schemas.",
)
app.add_typer(gbt_app, name="gbt")


@gbt_app.command("validate")
def gbt_validate(
    files: Annotated[list[Path], typer.Argument(help="XML files in a GB/T 24589.2 or 24589.4 output format")],
) -> None:
    """Check each file against the schema of its part and output file (told by its root's namespace and name). Exits
    1 if any file has findings."""
    bad = False
    for f in files:
        try:
            key, fmt, findings = gbt.validate(f)
        except gbt.GbtError as e:
            _fail(str(e))
        part = gbt.PARTS[key].standard
        typer.echo(f"{f}: {part} {fmt}: " + ("conforms" if not findings else f"{len(findings)} findings"))
        for x in findings:
            typer.echo(f"  line {x.line}: {x.message}")
        bad = bad or bool(findings)
    if bad:
        raise typer.Exit(1)


@gbt_app.command("xsd")
def gbt_xsd(
    output: Annotated[Path, typer.Option("--output", "-o", help="Directory to write the schemas into")],
) -> None:
    """Write each output file's schema, made from the element list (one self-contained file each)."""
    from lxml import etree

    n = 0
    for key in gbt.PARTS:
        d = output / f"GBT{key}"
        d.mkdir(parents=True, exist_ok=True)
        for fmt in gbt.formats(key):
            (d / f"{fmt}.xsd").write_bytes(
                etree.tostring(gbt.xsd(key, fmt), pretty_print=True, xml_declaration=True, encoding="UTF-8")
            )
            n += 1
    typer.echo(f"{n} schemas written to {output}")


@gbt_app.command("build")
def gbt_build(
    output: Annotated[Path | None, typer.Option("--output", "-o", help="Write gbt24589.json here")] = None,
    check: Annotated[
        bool,
        typer.Option(
            help="Compare with the list this normata ships, and its schemas with Annex A and B; exit 1 if not"
        ),
    ] = False,
) -> None:
    """Rebuild the GB/T 24589 element list from the PDFs (maintainers; needs `normata fetch --kind gbt` and
    pdfplumber)."""
    if output is None and not check:
        _fail("give --output FILE, --check, or both")
    try:
        if check:
            res = gbt.check()
            text = None
        else:
            text, notes = gbt.build()
    except (gbt.GbtError, sources.SourceError) as e:
        _fail(str(e))
    if check:
        for n in res.notes:
            typer.echo(f"note: {n}")
        for d in res.differences:
            typer.echo(d)
        typer.echo(f"{res.examples} of Annex B's examples accepted by the written schemas")
        if output is not None:
            text, _ = gbt.build()
    if output is not None and text is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text, encoding="utf-8")
    if check:
        if not res.same_text or res.differences:
            _fail("differs from the shipped list" if not res.same_text else "the written schemas differ", 1)
        typer.echo("same as the shipped list")
    else:
        for n in notes:
            typer.echo(f"note: {n}")


def main() -> None:
    app()
