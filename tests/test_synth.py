import json

import pytest
from typer.testing import CliRunner

from normata import sources, synth, validate
from normata.cli import app

pytestmark = pytest.mark.usefixtures("official")


def _check_broken(paths, broken, d):
    for b in broken:
        others = [p for p in paths if p.stem != b.format]
        r = validate.validate([d / b.file, *others])
        got = {(f.severity, f.code, f.entity, f.row, f.element) for f in r.findings if f.file.endswith(b.file)}
        want = {(e.severity, e.code, e.entity, e.row, e.element) for e in b.expected}
        assert got == want, b.change


def test_one_row_each(tmp_path):
    r = validate.validate(synth.generate(sources.names("xsd"), tmp_path, seed=3, rows=1))
    assert r.conforms and r.warnings == 0


@pytest.mark.parametrize(("seed", "rows", "formats"), [(0, 2, None), (1, 4, ["GL", "BAS", "SALE"])])
def test_conform_and_breakages_found(tmp_path, seed, rows, formats):
    paths = synth.generate(formats or sources.names("xsd"), tmp_path, seed=seed, rows=rows)
    r = validate.validate(paths)
    assert r.conforms
    assert r.warnings == 0, [f for f in r.findings][:5]
    assert all(f.xsd_valid for f in r.files)
    broken = synth.break_files(paths, tmp_path / "broken", seed=seed)
    assert len(broken) >= 10 * len(paths)
    assert {e.code for b in broken for e in b.expected} >= {
        "missing",
        "repeated",
        "type",
        "length",
        "fraction",
        "nil",
        "unexpected",
        "order",
        "required",
        "duplicate-key",
        "foreign-key",
    }
    _check_broken(paths, broken, tmp_path / "broken")


def test_same_seed_same_files(tmp_path):
    a = synth.generate(["GL", "BAS"], tmp_path / "a", seed=7)
    b = synth.generate(["GL", "BAS"], tmp_path / "b", seed=7)
    assert [p.read_bytes() for p in a] == [p.read_bytes() for p in b]


def test_foreign_keys_point_inside_the_set(tmp_path):
    paths = synth.generate(["GL", "BAS"], tmp_path, rows=3)
    r = validate.validate(paths)
    assert not [n for n in r.notes if n.code == "key-not-checked" and n.element == "GL_Account_Number"]
    assert r.warnings == 0


def test_cli(tmp_path):
    r = CliRunner().invoke(app, ["synth", "PAYROLL", "-o", str(tmp_path), "--rows", "2", "--broken"])
    assert r.exit_code == 0, r.output
    manifest = json.loads((tmp_path / "broken" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest and all(m["expected"] for m in manifest)
    assert (tmp_path / "PAYROLL.xml").exists()
    r = CliRunner().invoke(app, ["synth", "NOPE", "-o", str(tmp_path)])
    assert r.exit_code == 2
