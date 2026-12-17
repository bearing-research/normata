# normata: notes for coding agents

Read this before changing anything.

## What this is

Tools for the CICPA audit data standards T/CICPA 0101–0114: the element list, fetching the official XSDs and examples
by hash, a validator with a report by entity, row and element, a reader and writer, Parquet both ways, synthetic
conforming and broken test files, and converters from spreadsheets by a mapping (`normata.convert`).

## Rules

1. **This repository is public and general.** Nothing about any firm, client, person or private system goes in it:
   no real client data in code, tests, issues or logs. Tests use CICPA's published examples (fetched, not committed)
   and files made up for the tests.
2. **Do not ship the standards' prose, XSDs or example files.** The element list carries ids, names, types,
   representations, constraints, sources and keys only. Official files are downloaded at run time and checked by
   SHA-256 (`src/normata/data/sources.json`); never weaken that check or bundle the files.
3. **The XSD decides, by default** (owner, 17 December 2026). A breach of the official XSD is an error; where the
   standard text is stricter or different, the report adds a warning naming both. The owner cannot tell yet which
   source is right and expects to change this, so it is a policy (`src/normata/policy.py`, `--decides`, `--set`), not
   part of the checks: every finding keeps its basis (`xsd` or `text`), and no check may decide its own severity.
   Keep normata's own checks in agreement with lxml (`tests/test_validate.py::test_agrees_with_lxml`).
4. **Not affiliated with CICPA.** Keep the README's statement.
5. **Be exact about what has been shown.** Mark anything not tested on real files as such.

## Conventions

Python ≥ 3.12, uv (`uv.lock` committed), Typer for the command line, lxml for XML. All linting through pre-commit
(ruff, ruff-format, ty); keep the hook revs equal to `uv.lock`. Absolute imports. Specific exception types, never a
bare `Exception`. Tests fail on deprecation and resource warnings: fix them. Code, comments and docs in English;
element names in Chinese where the standards give them.
