# normata

Open-source tools for the Chinese audit data standards *注册会计师审计数据规范* (T/CICPA 0101–0114): read files in
the standards' XML formats, check them, and say exactly where they fall short, row by row and element by element.

normata is an independent project. It is **not affiliated with, endorsed by or maintained by the Chinese Institute of
Certified Public Accountants (CICPA)**. The standards and their files are CICPA's; for the authoritative text, read
the standards themselves on [cicpa.org.cn](https://www.cicpa.org.cn/).

## What it covers

| Standard | Title | XML format (XSD) |
|---|---|---|
| T/CICPA 0101 | 公共基础 | BAS |
| T/CICPA 0102 | 总账 | GL |
| T/CICPA 0103 | 销售 | SALE |
| T/CICPA 0104 | 银行流水 | BANK |
| T/CICPA 0105 | 采购 | PURCHASE |
| T/CICPA 0106 | 应收 | RECEIVABLE |
| T/CICPA 0107 | 应付 | PAYABLE |
| T/CICPA 0108 | 电子商务 | ECBAS, ECSALE, ECBANK, ECRC |
| T/CICPA 0109 | 存货 | INVENTORY |
| T/CICPA 0110 | 固定资产 | PPE |
| T/CICPA 0111 | 员工薪酬 | PAYROLL |
| T/CICPA 0112 | 资金及借款 | FUNDSBORROWINGS |
| T/CICPA 0113 | 税项 | TAX |
| T/CICPA 0114 | 租赁 | LEASE |

### GB/T 24589

GB/T 24589 (财经信息技术 会计核算软件数据接口) is covered in part:

| Part | Title | Status | Output files (formats) |
|---|---|---|---|
| GB/T 24589.1—2024 | 企业 | not covered | (no free text) |
| GB/T 24589.2—2010 | 行政事业单位 | covered | 公共档案, 总账, 资产, 工资 |
| GB/T 24589.4—2011 | 商业银行 | covered | 11 |

Part 1, the one for companies, is a non-equivalent adoption of ISO 21378:2019, and the national standards portal
(openstd.samr.gov.cn) serves no text for it (nor for its withdrawn 2010 edition), so there is no source to build its
element list from by hash. It waits on the text. Parts 2 and 4 are in force and free to download from the portal;
normata fetches their PDFs by hash (`normata fetch --kind gbt`, or `--from-dir` with PDFs saved by hand, since the
download server wants the portal's page as Referer) and builds from them the same kind of element list it ships for
CICPA's standards, `src/normata/data/gbt24589.json`: ids, names, types, lengths, enumerations and the file structure
of every output file, no prose. Each table is a Frictionless resource (`gbt24589.2.t0101` and so on, `gbt:paths`
naming every output file and place it occurs in).

```
normata gbt xsd -o schemas/            # 15 XML Schemas, GBT24589.2/总账.xsd and so on
normata gbt validate export/*.xml      # findings by line and element; exit 1 if any
normata gbt build --check              # rebuild from the PDFs and compare with the shipped list
```

The standards print their XML Schemas (Annex A) and an example of each file (Annex B) in the PDF, not as files.
`normata gbt build` reads them back from the PDF's text: what the tests and `--check` show is that, for all 15
output files, the rebuilt Annex A schema compiles, the schema normata writes from its element list states the same
elements, types and facets, and each rebuilt Annex B example is accepted by it. Chapter 4's element table is
compared with Annex A, and where they differ the build prints a note and follows Annex A. Differences found in
GB/T 24589.4—2011: 011202–011207 (柜员 elements) worded otherwise, 030504 房屋类别 against 房屋类型, 030610 保险费
missing from chapter 4, and, in every 核心会计 file, 050202 and 050203 swapped. In Annex B, a value mixing Chinese
and ASCII characters comes out of the PDF with its Chinese part first; the examples are only used to test the
schemas, so this does not reach the element list.

Not yet shown: that the PDFs' hashes are stable across downloads (one download each, 18 December 2026; a GitHub
Actions runner fetching them got bytes with another hash, not examined, so CI skips the rebuild test and runs the
rest on the shipped list); and anything on a file exported by real
accounting or banking software. The namespaces are checked against the PDF's text only by their letters, digits and
dots, since the text loses the other punctuation (`:` and `/`).

### AICPA Audit Data Standards

The CICPA standards follow the AICPA Audit Data Standards (ADS) closely: many element names are the same. normata
ships crosswalks from six ADS standards to CICPA's fields, so a file in one can be read for the other
and a reader of either can see what the other has:

| Crosswalk | ADS standard | Tables | Fields | same | renamed | partial | none | CICPA |
|---|---|---|---|---|---|---|---|---|
| `ads-base` | Base | 4 | 28 | 9 | 9 | 10 | 0 | 0101 |
| `ads-gl` | General Ledger | 4 | 69 | 25 | 24 | 18 | 2 | 0101, 0102 |
| `ads-o2c` | Order to Cash | 14 | 379 | 88 | 112 | 168 | 11 | 0101, 0103, 0106 |
| `ads-p2p` | Procure to Pay | 14 | 365 | 75 | 115 | 167 | 8 | 0101, 0105, 0107 |
| `ads-inventory` | Inventory Subledger | 8 | 174 | 31 | 54 | 63 | 26 | 0109 |
| `ads-fa` | Fixed Asset Subledger | 4 | 117 | 1 | 65 | 47 | 4 | 0110 |

Base, GL, O2C and P2P are the July 2015 editions, Inventory March 2017, Fixed Asset December 2017. The Base
Standard (users, business units, segments, tax authorities, and the flat-file format the others share) is no longer
published by the AICPA; its crosswalk is read from XBRL Japan's Japanese translation (June 2019), which prints the
field names, levels, types and lengths in English, and records that PDF's hash. Its business units become CICPA
business segments without the type name CICPA requires; its users' first and last names, one CICPA name; its
department name, CICPA's department code (both partial); its segment listings, CICPA's business segments or
customized accounting items (partial). Where ADS fixes a field's codes and CICPA writes them otherwise, the crosswalk
lists both and the mapping translates them (the user's `Active` and `Inactive`, CICPA's `true` and `false`).

```
normata crosswalk ads-o2c              # each ADS field: level, relation, CICPA fields, a note
normata crosswalk ads-o2c --unmapped   # CICPA fields of the tables it reaches that no ADS field maps to
normata crosswalk ads-gl --mapping maps/   # convert mappings for ADS flat files: maps/ads-gl-GL.json, -BAS.json
normata convert maps/ads-gl-GL.json GL_Detail_20260101_20261231.txt Trial_Balance_20260101_20261231.txt -o GL.xml
```

`--mapping` writes, per CICPA format, a mapping for `normata convert` that reads the ADS flat files (pipe-delimited
`.txt`, named as ADS names them) from the `same` and `renamed` fields; partial matches are left out for a person to
add; a table whose file is not given, and a field a file lacks, are left out, and `convert` lists them. The converted file is then validated as usual, so the report
says which of CICPA's required elements the ADS extract did not supply. Code values are copied as ADS writes them
(`D` and `C`, for one), not translated, except the few the crosswalk lists. Times are read as ADS writes them, HHMM
(`1012` is 10:12).

Tried on one extract normata did not make (20 December 2026): the GL_Detail and Trial_Balance files the AICPA's
audit data analytics group published with its Python examples (GitHub, `AICPA-AuditDataAnalytics2018`, Apache-2.0),
made from SAP demonstration data, not a company's books: 28,160 journal lines and 319,140 balance rows. Both converted
with no unreadable cell, and the files validated in 99 seconds. What it showed: the extract is not quite ADS (comma-delimited
rather than pipe-delimited, which the reader detects; `JE_Header_ Description` with a space, which header matching
ignores; `Balance_As_Of_Date` for ADS's `Balance_AsOf_Date`, holding the balance, so it is left out with a note; no
opening or closing amounts or currencies); SAP's debit and credit codes `S` and `H` are copied as they stand; 23,137
lines carry 19000101 as their effective date, which is a valid date and so not reported; and the balances are kept by
business unit and ledger, which CICPA's trial balance holds in its business segments, a partial match the mapping
leaves out, so 290,796 rows repeat the key of account, year and period (warnings). Still not tried: an ADS extract
from a company's own system, and the subledger crosswalks on any extract.

`same` is the same meaning and name, `renamed` the same meaning under another name, `partial` part of it or one of
several CICPA elements, `none` no CICPA element. Most partial matches come from a few differences of design: ADS
gives order, shipment, receipt and invoice amounts in the functional, reporting and local currencies, CICPA in the
transaction currency (the same only where the currencies agree); ADS has three taxes per row, CICPA one; ADS's
business unit and free segments against CICPA's named business segments; product descriptions and groups, which
CICPA keeps in its product list; billing addresses against CICPA's tax-registration address, and the physical address
read as CICPA's office address. In the subledgers: ADS's serial and lot detail tables, which CICPA folds into the
on-hand and count rows (one row per lot or serial number), and ADS's material cost table, which CICPA has not (its
costs are on the on-hand rows), have no field CICPA holds as such (each is partial or none) and so give no convert table; ADS's fixed-asset register
carries the depreciation and gain or loss accounts and the retirement and disposal dates that CICPA keeps in its
depreciation and removal tables; ADS marks serial and lot tracking with flags where CICPA holds the numbers. Every level-1 GL journal field has a counterpart; in O2C and P2P the level-1 fields
without one are the invoice amounts in the reporting currency and the adjustment-type lists.

The crosswalks keep ADS's field names, positions, levels, types and suggested lengths, and normata's own short notes,
never the ADS documents' text; the ADS PDFs are free with an AICPA account and are not downloaded by normata. Where
the ADS misprints (a field number repeated or skipped, or numbered 9.5 and 15.5 in Inventory; names printed with spaces; P2P's Goods_Received prints Receipt_Amount_Local twice, the
second being its currency), the note says so. Code values (debit and credit, reversal, account types, posting status)
were not compared, since CICPA's lists are in its prose. Not yet tried on a real ADS extract.

### What normata ships, and what it downloads

normata ships the **element list** only: each data element's identifier, Chinese and English name, data type,
representation, 必选/可选 and source, and each table's columns in order with their primary and foreign keys
(2,457 elements, 265 tables). It does not reproduce the standards' prose (the 说明 of each element, or any other
text).

The element list is a [Frictionless Data Package](https://datapackage.org/) (v2),
`src/normata/data/datapackage.json`: one resource per entity, whose Table Schema lists the XSD's elements in order
with their types, `required`, lengths, primary key and foreign keys, and, as extra properties, what Table Schema
cannot say (`xsd:totalDigits`, `xsd:fractionDigits`, `xsd:length`) and the standard's own element (`cicpa:id`,
`cicpa:zh`, `cicpa:type`, `cicpa:repr`, `cicpa:constraint`, `cicpa:source`, `cicpa:standard`). Decimal digits are
the XSD's, kept apart from `cicpa:repr`, because the text's representation and the XSD disagree in places.
`src/normata/package.py` describes it in full. It is the one source normata's other schemas are generated from:

```
normata export -o schemas/           # all 17 formats; or name some: normata export -o schemas/ GL BAS
```

writes `datapackage.json`, `xsd/GL.xsd` (in CICPA's shape, without its documentation text), `json-schema/GL/<entity>.json`
(JSON Schema 2020-12 for one row: each value the text the XML holds, so decimals stay exact, null where nil) and,
with `normata[parquet]`, `GL/<entity>.parquet`, where the package's resources point (no rows, the Arrow schema:
decimal(p,s) from the XSD's digits). The tests check that, for every format, the package reads into the same facts as CICPA's XSD, the generated
XSD does too and accepts CICPA's example, it and CICPA's XSD give the same verdict on 184 synthetic files
broken one change at a time, the JSON Schemas accept every example row and refuse exactly the values the validator
refuses in those files, and the Parquet files `to-parquet` writes have the exported Arrow schemas. Known gap: a
JSON Schema pattern checks a date's day against its month and leap years only for years 1 to 9999, as the validator
does. The package passes frictionless-py 5.21's descriptor validation; it was not checked against the v2 profile at
datapackage.org, which was out of reach.

CICPA's official XSDs (文件输出格式) and example files (实例) are not in this repository. `normata fetch` downloads
them from the notices that issued them, checks each archive and each file against the SHA-256 recorded in
`src/normata/data/sources.json`, and keeps them in a cache (`NORMATA_CACHE`, else the platform's cache directory).
Every later read checks the hash again. If CICPA reissues a file, its hash no longer matches and normata refuses it
until a release has been checked against the new one. Without internet access, download the six zip files by hand
and run `normata fetch --from DIR`. `normata fetch --kind standard` (or `--kind all`) also downloads the standards'
fourteen PDFs the same way; only `normata build` needs them.

| Notice | Standards | Files |
|---|---|---|
| [2023](https://www.cicpa.org.cn/xxfb/tzgg/202303/t20230327_64020.html) | 0101–0104 | BAS, GL, SALE, BANK |
| [2024](https://www.cicpa.org.cn/xxfb/tzgg/202412/t20241210_65178.html) | 0105–0108 | PURCHASE, RECEIVABLE, PAYABLE, ECBAS, ECSALE, ECBANK, ECRC |
| [2026](https://www.cicpa.org.cn/xxfb/tzgg/202610/t20261010_66113.html) | 0109–0114 | INVENTORY, PPE, PAYROLL, FUNDSBORROWINGS, TAX, LEASE |

## Install and use

Python 3.12 or later.

```
uv tool install git+https://github.com/bearing-research/normata   # or: pip install from a clone
normata fetch                         # the official XSDs and examples, checked by hash
normata validate GL.xml BAS.xml       # a conformance report; exit status 1 if any error
normata validate GL.xml -f json -o report.json
normata validate GL.xml --decides text  # which source's breaches are errors: xsd (default), text or both
normata conflicts SALE                # where the standard's text and its XSD disagree
normata show GL_Trial_Balance         # an entity's elements: XSD type, the text's element, keys
normata show 010107001                # an element, and the tables that use it
normata to-parquet GL.xml -o gl/      # one typed Parquet file per entity (pip install 'normata[parquet]')
normata from-parquet gl/ --format GL -o GL.xml
normata sheets ledger.xlsx            # each sheet's first rows with column letters (pip install 'normata[convert]')
normata mapping-schema                # the JSON Schema of a conversion mapping
normata convert map.json ledger.xlsx -o GL.xml --lineage cells.csv
```

From Python, `normata.xmlfile.read` streams a file's rows and `normata.xmlfile.write` writes rows (str, int,
Decimal, bool, date, time, datetime) in the XSD's order, with xsi:nil for a missing nillable value and an empty
element for a missing required one, so validation shows what is missing rather than normata making it up.

`normata synth` writes made-up test files: conforming files for any set of formats (`normata synth GL BAS -o
synth/`; foreign keys point at rows of the same set, so GL's account numbers are BAS's) and, with `--broken`, copies
that each break one thing (an element removed or repeated, a value of the wrong type, too long, with too many
decimal places, nil where it may not be, an unknown element, a row out of order, a 必选 value empty, a value longer
than the text allows, a primary key repeated, a foreign key pointing nowhere), with `broken/manifest.json` listing
the findings each must produce. The same seed gives the same files. The values carry no accounting sense: they test
software that reads and writes the formats, not audit work.

Parquet is a working copy for analysis; the XML stays the normative form. Columns are typed by the XSD (decimals with
its digits, dates, times, timestamps without time zone, booleans), and each column's metadata carries the element's
identifier and Chinese name. A value its type cannot hold (a time zone, more than six decimal places of a second)
stops the conversion, naming the row and element.

`normata convert` turns the spreadsheets a client actually sends (xlsx, xls, xlsb, ods, csv) into a CICPA file by a
mapping, a JSON file that says, for each entity, which file and sheets hold its rows, where the header is (one or two
rows, merged cells included; a header that covers several columns must be named by letter), which rows to skip (subtotals, carried-forward lines), and where each element comes
from: a column by header or letter, a template of several columns, a constant, a debit and a credit column (amount,
signed amount or side), or a line number within a group such as a voucher. Values are read by rule, never guessed: a
cell that cannot be read as its element's type is reported with its file, sheet and cell, and no file is written
unless `--force`. The output is then validated like any other file. `--lineage` writes the source cells of every
value. A mapping is written once per software layout, by a person or an agent (`normata mapping-schema` describes
it).

## How a file is checked

**By default the XSD decides.** A file conforms when it follows the official XSD; every breach is an **error**. normata checks
everything the XSD requires while it reads the file, so files of any size fit in memory: the root element and its
namespace, the order of the entities, each row's elements (missing, unexpected, repeated, out of order), `xsi:nil`,
and each value's type, length, total digits and decimal places. It then validates the whole file with lxml against
the same XSD (`--no-lxml` skips this), a thousand rows at a time where the XSD makes rows independent, as all 17 of
CICPA's do, since libxml2's time grows with the square of the rows when many have errors (28,160 rows with errors took 261 seconds
whole, 347,300 rows take 99 seconds in slices); an lxml error on a line where normata found none is
reported as it stands (code `xsd`), so a gap in normata's own checks cannot pass a file the XSD rejects.

**The standard's text adds warnings.** The text and the XSDs do not always agree (`normata conflicts` lists 363
differences). Where the text asks for more than the XSD, the report says so as a **warning**, naming both:

- `required`: the element is 必选 in the text but empty or nil (an XSD string with minLength 0 accepts an empty
  value; 162 elements are 必选 in the text but nillable in the XSD, or the other way round);
- `length`, `digits`, `fraction`: the value fits the XSD but not the text's representation (for example 备注
  Remarks is C..25 in the text and maxLength 500 in the XSDs);
- `duplicate-key`: a row repeats another's primary key (keys are in the text only);
- `foreign-key`: a value has no row to refer to among the files given (validate related files together; a key whose
  target is in none of them is listed as not checked).

**Which source is right is not settled**, so this rule is a setting, not part of the checks. Every finding records
its basis (`xsd` or `text`), and `--decides text` (text errors, XSD warnings) or `--decides both` (both errors)
changes the rule for a whole run. `--set KEY=error|warning|ignore` overrides it more narrowly, the most specific key
winning: an element and code (`010101005:length=error`), an element id, a code (`duplicate-key=error`), or a basis
(`text=ignore`). The report states the rule it used. From Python, pass `normata.policy.Policy` to `validate`.

Where the two differ in kind, such as a time written `YYYYMMDDThhmmss` in the text and `xs:time` in the XSD, the
value is checked against the XSD alone and the difference is listed once as a note (`--notes`).

Each finding carries the file, line, entity, row number (among that entity's rows), element name and identifier, the
value and the row's primary key. Counts cover every finding; the report keeps the first 20 of each kind per element
(`--examples`).

### Errata: proposed corrections, only on request

`--errata` (on `validate`, `conflicts` and `export`) checks against normata's own proposed corrections instead of the
standards and XSDs as published. `src/normata/data/errata.json` lists 246 places where the text and the XSDs
disagree, each with a fix, the side it changes, whether it is an obvious correction (勘误, 49) or a judgement for the
drafting group (建议, 197), the rule and the reason. **These are normata's proposals, not CICPA's, and CICPA has not
reviewed them.** Without `--errata`, nothing changes.

What can be applied mechanically is applied: 133 operations on the downloaded XSDs (nillable, type and facets, two
renames; in memory, CICPA's files are never rewritten) and 196 of the 213 text fixes (a per-table 必选/可选, a
representation, a data type, an English name, a column's element, one missing definition; `src/normata/errata.py`
lists what is not). With them, `normata conflicts --errata` leaves 135 of the 363 differences: 130 are C..ul against
the XSDs' maxLength 2000, a series-wide question not among the 246, and 5 are named in the tests (three in 0108's
restated SALE tables, one table missing a column, one name differing in case). 15 of the 17 official examples
conform under the errata; SALE and ECSALE do not, only where an element is renamed (Invoice_date, Marketing_ID) or
retyped (Payment_Time, a time where the fix asks for a date and time).

Each entry also lists the AICPA Audit Data Standards fields that the crosswalks map to the same element in the same
table (`ads`). ADS marks each field level 1 (required where the system has it) or level 2 (recommended). Where text
and XSD disagree on 必选/可选 in a table and ADS has a field with the same meaning there, its level decides (rule R7):
in 7 entries it agrees with the XSD; in 8 it sides with the text, so the XSD changes: the functional-currency amount
becomes 必选 in the receivable and payable balance, receipt, payment and application tables (whose XSDs otherwise
require no amount at all; the official examples fill it), and the entry date and time of fixed-asset depreciation
become 可选. Partial matches, and ADS's suggested lengths, settle nothing. ADS and CICPA are different standards, so
this is evidence for the drafting group, not proof.

## Status

Built: the element list, fetching the official files by hash, the validator and its report (text, JSON, CSV), the
conflict list, reading and writing XML, and Parquet both ways (the 17 examples go to Parquet and back with the same
values, and still conform). Tested on CICPA's 17 example files (all conform) and on 200 random breakages of them, where
normata's own checks find an error exactly when lxml finds the file invalid.

Synthetic files: generated for all 17 formats together they conform with no warnings, and each broken copy
produces exactly the findings its manifest lists (checked for several seeds and sizes in the tests).

Converters: tested on spreadsheets made up for the tests (two-row headers, merged cells, subtotal rows, debit and
credit columns, dates written several ways, amounts as text, a sheet per month), and once on a real audit working-paper
workbook for cash, masked, which is not in this repository (17 December 2026): its account listing to period balances and
a chart of accounts, its cut-off tests to voucher lines, its confirmation summary to bank accounts, 213 rows, every
amount read (the four balance totals equal the workbook's own), no cell unreadable. It found that a header merged across two columns (项目 over C:D) was refused with a message
that did not say why; it now says so and asks for the column's letter, since the other column may hold values of its
own, as a bank account number does there. A review of that change found two older faults, fixed: a skipped subtotal
row passed its text down to the rows below it under `fill_down`, and a pattern whose optional group did not take part
left the value empty without an issue. What such a workbook cannot give is the point of the report:
its voucher lines name accounts by name, not code, and most 必选 elements are absent. Not yet
tried on real exports from accounting software.

Not yet shown: that every key row of the standards was parsed (the build checks that each key table is numbered 1..n
and names only elements of its table, but there is no independent count; one foreign key, 特定要素ID in 0113's
电子发票特定要素映射表, refers to any of ten tables and is reported as not checked); GB/T 24589 part 1 (above).

## How the element list is made

`normata build` rebuilds the package from the standards' PDFs (`normata fetch --kind all`) and the XSDs, with poppler's
`pdftotext -layout`: chapter 6 gives each element's attributes (the 说明 prose is read past, never kept), chapter 7
each table's elements in order and its keys, matched in order to the XSD's entities; each foreign key is resolved to
the table and element the standard names (`src/normata/build.py` says how). `--output FILE` writes the package;
`--check` compares it with the one normata ships, and the tests run it when pdftotext is installed. The PDFs are
not in this repository.

Moving this into the package (17 December 2026) corrected 11 key rows that the first, one-off scripts had missed or
left unresolved, where a name or a referred-to table wraps across lines in the PDF (0110, 0112, 0113, 0114) or a
table is referred to under its 风控 heading (0108). All are now checked except 0113's 特定要素ID (above).

## Development

```
uv sync
uv run pre-commit install            # ruff, ruff-format, ty and file checks on every commit
uv run normata fetch                 # the tests need the official files
uv run pytest
```

## Licence

Apache-2.0, for normata's code. The standards, their XSDs and example files remain CICPA's.
