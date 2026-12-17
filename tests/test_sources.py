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
    assert {p.kind for p in pkgs} == {"xsd", "example"}
    assert len(sources.names("xsd")) == 17
    assert all(p.url.startswith("https://www.cicpa.org.cn/") for p in pkgs)
