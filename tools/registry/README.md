# Reading the element list from the standards

These scripts made the element list in `src/normata/data/` (17 December 2026). They are kept as they were run, for
the record; they expect the standards' PDFs and the official XSDs under `/tmp/cicpa/std` (edit `D` to run them
elsewhere) and are not part of the package.

- `parse_pdf.py STANDARD.txt`: chapter 6 (each element's 标识符, 中文名称, 英文名称, 说明, 数据类型, 表示, 约束条件,
  数据来源) and chapter 7 (each table's elements in order and its key table) from `pdftotext -layout` output, as JSON.
- `parse_xsd.py FORMAT.xsd`: each entity's elements with type, facets, minOccurs and nillable, as JSON.
- `compare.py`: joins the two, writes the element list, and prints every difference between text and XSD.
- `validate_examples.py`: validates each official example against its own XSD (all 17 are valid).

`../build_registry.py` turns their CSV output into `src/normata/data/` without the 说明 prose. The PDFs themselves
are not in this repository; they are linked from the CICPA notices listed in the README.
