"""Parquet as a working copy of a CICPA XML file: one Parquet file per entity, typed by the XSD.

    DIR/GL_Trial_Balance.parquet, DIR/GL_Details.parquet, …

Columns are named as the XSD names the elements, in its order, and typed by it: xs:string as string, xs:decimal as
a decimal with the XSD's fractionDigits as its scale and room for totalDigits digits before the point (a value
may use every digit for its integer part), xs:boolean as bool, xs:date as date32, xs:time as time64
(microseconds), xs:dateTime as timestamp (microseconds, no time zone). xsi:nil is null; an empty string stays an
empty string. Each column's metadata carries the element's identifier, Chinese name and XSD type; the file's carries
the format, its namespace and the entity, so `from_parquet` can write the XML again.

The XML stays the normative form; Parquet is for analysis. Convert a file that conforms: a value its type cannot
hold (not a number, a date with a time zone, which Parquet's types here do not keep, seconds finer than a
microsecond) stops the conversion with the
row and element named. Needs pyarrow (`pip install normata[parquet]`).
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterator
from decimal import Decimal, InvalidOperation
from pathlib import Path

from normata import spec, xmlfile, xsd

try:
    import pyarrow as pa
    import pyarrow.parquet as pq
except ImportError as e:  # pragma: no cover
    raise ImportError("Parquet needs pyarrow: pip install 'normata[parquet]'") from e

BATCH = 50_000
# Seconds with a fraction: Python reads any number of digits but keeps six, silently.
FRACTION = re.compile(r"\.(\d+)")


class ConversionError(ValueError):
    """A value cannot be held in its column's Parquet type."""


def arrow_type(f: xsd.Field) -> pa.DataType:
    if f.base == "xs:decimal":
        if f.total_digits is None:
            return pa.string()
        scale = f.fraction_digits or 0
        # Arrow's precision counts the scale's digits too, so a value with totalDigits digits before the point (valid
        # XSD) needs totalDigits + scale.
        precision = f.total_digits + scale
        return pa.decimal128(precision, scale) if precision <= 38 else pa.decimal256(precision, scale)
    return {
        "xs:string": pa.string(),
        "xs:boolean": pa.bool_(),
        "xs:date": pa.date32(),
        "xs:time": pa.time64("us"),
        "xs:dateTime": pa.timestamp("us"),
    }[f.base]


def arrow_schema(schema: xsd.Schema, entity: str) -> pa.Schema:
    sp = spec.entity(schema.name, entity)
    fields = []
    for b in sp.bindings:
        meta = {"xsd_type": b.field.base}
        if b.element is not None:
            meta |= {"element_id": b.element.id, "zh": b.element.zh}
        fields.append(pa.field(b.field.name, arrow_type(b.field), nullable=True, metadata=meta))
    return pa.schema(fields, metadata={"format": schema.name, "namespace": schema.namespace, "entity": entity})


def _value(f: xsd.Field, v: str | None):
    if v is None:
        return None
    if f.base == "xs:string" or (f.base == "xs:decimal" and f.total_digits is None):
        return v
    s = v.strip()
    try:
        if f.base == "xs:decimal":
            return Decimal(s)
        if f.base == "xs:boolean":
            if s not in ("true", "false", "1", "0"):
                raise ValueError(s)
            return s in ("true", "1")
        if s.endswith("Z") or (len(s) > 10 and s[-6] in "+-" and s[-3] == ":"):
            raise ConversionError(f"{s!r}: a time zone, which the Parquet copy does not keep")
        if (m := FRACTION.search(s)) and m.group(1)[6:].strip("0"):
            raise ConversionError(f"{s!r}: seconds finer than a microsecond, which the Parquet copy does not keep")
        if f.base == "xs:date":
            return dt.date.fromisoformat(s)
        if f.base == "xs:time":
            return dt.time.fromisoformat(s)
        if f.base == "xs:dateTime":
            return dt.datetime.fromisoformat(s)
    except (ValueError, InvalidOperation) as e:
        if isinstance(e, ConversionError):
            raise
        raise ConversionError(f"{v!r} is not a valid {f.base}") from e
    raise ConversionError(f.base)


def to_parquet(xml_path: str | Path, out_dir: str | Path) -> dict[str, int]:
    """Write each entity of the file as DIR/<entity>.parquet. Returns rows written by entity."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    fmt, rows = xmlfile.read(xml_path)
    schema = xsd.official(fmt)
    writers: dict[str, pq.ParquetWriter] = {}
    buffers: dict[str, list[dict]] = {}
    counts: dict[str, int] = {}
    numbers: dict[str, int] = {}

    def flush(entity: str) -> None:
        if buffers.get(entity):
            s = writers[entity].schema
            try:
                table = pa.Table.from_pylist(buffers[entity], schema=s)
            except pa.ArrowException as e:
                raise ConversionError(f"{entity}: {e}") from e
            writers[entity].write_table(table)
            buffers[entity] = []

    try:
        for row in rows:
            if row.entity not in schema.entities:
                raise ConversionError(f"{row.entity} is not an entity of {fmt}")
            numbers[row.entity] = numbers.get(row.entity, 0) + 1
            if row.entity not in writers:
                writers[row.entity] = pq.ParquetWriter(
                    out / f".{row.entity}.parquet.tmp", arrow_schema(schema, row.entity)
                )
                buffers[row.entity] = []
            converted = {}
            for f in schema.entities[row.entity]:
                try:
                    converted[f.name] = _value(f, row.values.get(f.name))
                except ConversionError as e:
                    raise ConversionError(f"{row.entity} row {numbers[row.entity]}, {f.name}: {e}") from e
            buffers[row.entity].append(converted)
            counts[row.entity] = counts.get(row.entity, 0) + 1
            if len(buffers[row.entity]) >= BATCH:
                flush(row.entity)
        for e in writers:
            flush(e)
    except BaseException:
        for e, w in writers.items():
            w.close()
            (out / f".{e}.parquet.tmp").unlink(missing_ok=True)
        raise
    for e, w in writers.items():
        w.close()
        (out / f".{e}.parquet.tmp").replace(out / f"{e}.parquet")
    # An entity this file lacks must not keep a file from an earlier run, or from_parquet would write it back.
    for e in schema.order:
        if e not in writers:
            (out / f"{e}.parquet").unlink(missing_ok=True)
    return counts


def _rows(schema: xsd.Schema, in_dir: Path) -> Iterator[tuple[str, dict]]:
    for entity in schema.order:
        p = in_dir / f"{entity}.parquet"
        if not p.exists():
            continue
        f = pq.ParquetFile(p)
        meta = f.schema_arrow.metadata or {}
        if meta.get(b"format", schema.name.encode()) != schema.name.encode():
            raise ConversionError(f"{p} is from format {meta[b'format'].decode()}, not {schema.name}")
        for batch in f.iter_batches(batch_size=BATCH):
            for values in batch.to_pylist():
                yield entity, values


def from_parquet(in_dir: str | Path, format_name: str, xml_path: str | Path) -> int:
    """Write the entities found in DIR (<entity>.parquet) as one XML file of the format. Returns rows written."""
    schema = xsd.official(format_name.upper())
    d = Path(in_dir)
    if not d.is_dir():
        raise ConversionError(f"{d} is not a directory")
    known = {f"{e}.parquet" for e in schema.order}
    stray = sorted(p.name for p in d.glob("*.parquet") if p.name not in known)
    if stray:
        raise ConversionError(f"not entities of {schema.name}: {', '.join(stray)}")
    if not any((d / name).exists() for name in known):
        raise ConversionError(f"{d} holds no <entity>.parquet file of {schema.name}")
    return xmlfile.write(xml_path, schema.name, _rows(schema, d), schema, grouped=True)
