import hashlib
import io
import zipfile

import pytest

from normata import sources


def _package(tmp_path, body=b"<xs:schema/>"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("附件5：文件输出格式/TOY.xsd", body)
    data = buf.getvalue()
    (tmp_path / "toy.zip").write_bytes(data)
    pkg = sources.Package(
        "test-format",
        "xsd",
        "https://example.invalid/notice.html",
        "https://example.invalid/toy.zip",
        hashlib.sha256(data).hexdigest(),
        (sources.OfficialFile("TOY", "附件5：文件输出格式/TOY.xsd", hashlib.sha256(body).hexdigest()),),
    )
    return pkg


@pytest.fixture
def toy(tmp_path, monkeypatch):
    pkg = _package(tmp_path)
    monkeypatch.setattr(sources, "packages", lambda: (pkg,))
    return pkg


def test_fetch_from_dir_and_read(tmp_path, toy):
    root = tmp_path / "cache"
    written = sources.fetch(("xsd",), from_dir=tmp_path, root=root)
    assert [p.name for p in written] == ["TOY.xsd"]
    assert sources.read("xsd", "TOY", root) == b"<xs:schema/>"
    assert sources.fetch(("xsd",), from_dir=tmp_path, root=root) == []


def test_changed_cache_file_refused(tmp_path, toy):
    root = tmp_path / "cache"
    sources.fetch(("xsd",), from_dir=tmp_path, root=root)
    (root / "xsd" / "TOY.xsd").write_bytes(b"<xs:schema>changed</xs:schema>")
    with pytest.raises(sources.SourceError, match="does not match"):
        sources.read("xsd", "TOY", root)


def test_reissued_package_refused(tmp_path, monkeypatch):
    pkg = _package(tmp_path)
    pkg = sources.Package(pkg.id, pkg.kind, pkg.notice, pkg.url, "0" * 64, pkg.files)
    monkeypatch.setattr(sources, "packages", lambda: (pkg,))
    with pytest.raises(sources.SourceError, match="reissued"):
        sources.fetch(("xsd",), from_dir=tmp_path, root=tmp_path / "cache")


def test_missing_from_cache(tmp_path, toy):
    with pytest.raises(sources.SourceError, match="normata fetch"):
        sources.read("xsd", "TOY", tmp_path / "empty")


def test_recorded_packages():
    pkgs = sources.packages()
    assert {p.kind for p in pkgs} == {"xsd", "example", "standard", "gbt"}
    assert len(sources.names("xsd")) == 17
    assert sources.names("standard") == [f"01{n:02d}" for n in range(1, 15)]
    assert sources.names("gbt") == ["24589.2", "24589.4"]
    assert all(p.url.startswith("https://www.cicpa.org.cn/") for p in pkgs if p.kind != "gbt")
    gbt = [p for p in pkgs if p.kind == "gbt"]
    assert all(p.referer and p.notice.startswith("https://openstd.samr.gov.cn/") for p in gbt)
    assert [p.file_name for p in gbt] == ["GBT+24589.2-2010.pdf", "GBT+24589.4-2011.pdf"]


def test_single_file_package(tmp_path, monkeypatch):
    """A standard's PDF is a package of its own, not a zip."""
    body = b"%PDF-1.7 made up"
    (tmp_path / "0199.pdf").write_bytes(body)
    h = hashlib.sha256(body).hexdigest()
    pkg = sources.Package(
        "T/CICPA 0199",
        "standard",
        "https://example.invalid/notice.html",
        "https://example.invalid/0199.pdf",
        h,
        (sources.OfficialFile("0199", "", h),),
    )
    monkeypatch.setattr(sources, "packages", lambda: (pkg,))
    root = tmp_path / "cache"
    assert [p.name for p in sources.fetch(("standard",), from_dir=tmp_path, root=root)] == ["0199.pdf"]
    assert sources.read("standard", "0199", root) == body
    (tmp_path / "0199.pdf").write_bytes(body + b" changed")
    with pytest.raises(sources.SourceError, match="reissued"):
        sources.fetch(("standard",), from_dir=tmp_path, root=tmp_path / "other")
