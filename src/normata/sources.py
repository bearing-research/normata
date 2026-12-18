"""CICPA's official files: the XSDs ("文件输出格式"), example XML files ("实例") and the standards' PDFs; and the PDFs of
GB/T 24589.2 and 24589.4 from the national standards portal (kind `gbt`, normata.gbt).

normata does not ship them. `fetch` downloads each package from cicpa.org.cn, checks the archive and every file in it
against the SHA-256 recorded in data/sources.json, and keeps the files in a cache directory (NORMATA_CACHE, else the
platform's cache directory). Every read checks the file's hash again, so a cached file that changed is never used. If
CICPA reissues a package the hashes no longer match and `fetch` refuses it: a new release of normata records the new
files after the element list has been compared with them.

Where the machine cannot reach cicpa.org.cn, `fetch(from_dir=...)` takes the same files downloaded by hand.

The PDFs (kind `standard`) are only needed to rebuild the element list (`normata.build`); a package of that kind is
the PDF itself, not a zip. So are the GB/T PDFs (`normata.gbt`). The portal serves those only to a request that
comes from the standard's page (`referer`), and names them otherwise than their address does (`file_name`): the
name to give a hand-downloaded copy in `fetch(from_dir=...)`.
"""

from __future__ import annotations

import functools
import hashlib
import io
import json
import os
import sys
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass
from importlib import resources
from pathlib import Path, PurePosixPath

USER_AGENT = "normata (https://github.com/bearing-research/normata)"


class SourceError(Exception):
    """An official file is missing, could not be downloaded, or does not match its recorded hash."""


@dataclass(frozen=True)
class OfficialFile:
    name: str  # BAS, GL, … (the XSD's root element and file name, upper case)
    member: str  # path inside the zip; empty where the package is the file itself
    sha256: str


@dataclass(frozen=True)
class Package:
    id: str  # 2023-format
    kind: str  # xsd, example or standard
    notice: str  # the CICPA notice page that links it
    url: str
    sha256: str
    files: tuple[OfficialFile, ...]
    local_name: str = ""  # the file's name where it is not the last part of its URL
    referer: bool = False  # the server serves it only to a request from the notice page

    @property
    def file_name(self) -> str:
        return self.local_name or PurePosixPath(self.url).name


@functools.cache
def packages() -> tuple[Package, ...]:
    with resources.files("normata.data").joinpath("sources.json").open(encoding="utf-8") as f:
        data = json.load(f)
    return tuple(
        Package(
            id=p["id"],
            kind=p["kind"],
            notice=p["notice"],
            url=p["url"],
            sha256=p["sha256"],
            files=tuple(OfficialFile(n, f["member"], f["sha256"]) for n, f in p["files"].items()),
            local_name=p.get("file_name", ""),
            referer=p.get("referer", False),
        )
        for p in data["packages"]
    )


def cache_dir() -> Path:
    if d := os.environ.get("NORMATA_CACHE"):
        return Path(d)
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return base / "normata"


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


CICPA_KINDS = ("xsd", "example", "standard")
KINDS = (*CICPA_KINDS, "gbt")  # gbt is fetched only when asked for: it comes from another server
_SUFFIX = {"xsd": "xsd", "example": "xml", "standard": "pdf", "gbt": "pdf"}


def _path(kind: str, name: str, root: Path | None = None) -> Path:
    return (root or cache_dir()) / kind / f"{name}.{_SUFFIX[kind]}"


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _download(url: str, referer: str = "") -> bytes:
    headers = {"User-Agent": USER_AGENT}
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.read()
    except OSError as e:
        raise SourceError(f"could not download {url}: {e}") from e


def _unpack(pkg: Package, data: bytes, root: Path | None) -> list[Path]:
    if _sha256(data) != pkg.sha256:
        raise SourceError(
            f"{pkg.file_name} ({pkg.id}) does not match its recorded SHA-256; its issuer may have reissued it "
            f"(see {pkg.notice}). This normata release only uses the files it was checked against."
        )
    if not pkg.files[0].member:  # the package is the file
        (f,) = pkg.files
        p = _path(pkg.kind, f.name, root)
        _write(p, data)
        return [p]
    out = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        by_base = {PurePosixPath(i.filename).name.upper(): i for i in z.infolist()}
        for f in pkg.files:
            info = by_base.get(PurePosixPath(f.member).name.upper())
            if info is None:
                raise SourceError(f"{pkg.file_name} has no {f.member}")
            body = z.read(info)
            if _sha256(body) != f.sha256:
                raise SourceError(f"{f.member} in {pkg.file_name} does not match its recorded SHA-256")
            p = _path(pkg.kind, f.name, root)
            _write(p, body)
            out.append(p)
    return out


def fetch(
    kinds: tuple[str, ...] = ("xsd", "example"), from_dir: Path | None = None, root: Path | None = None
) -> list[Path]:
    """Download (or take from from_dir) every package of the given kinds, check it and unpack it into the cache.
    Files already cached with the right hash are not downloaded again."""
    written = []
    for pkg in packages():
        if pkg.kind not in kinds:
            continue
        if all(_cached(pkg.kind, f, root) for f in pkg.files):
            continue
        if from_dir is not None:
            local = Path(from_dir) / pkg.file_name
            if not local.exists():
                raise SourceError(f"{local} not found (download {pkg.url}, linked from {pkg.notice})")
            data = local.read_bytes()
        else:
            data = _download(pkg.url, pkg.notice if pkg.referer else "")
        written += _unpack(pkg, data, root)
    return written


def _cached(kind: str, f: OfficialFile, root: Path | None) -> bool:
    p = _path(kind, f.name, root)
    return p.exists() and _sha256(p.read_bytes()) == f.sha256


def _find(kind: str, name: str) -> OfficialFile:
    for pkg in packages():
        if pkg.kind == kind:
            for f in pkg.files:
                if f.name == name.upper():
                    return f
    raise SourceError(f"no official {kind} named {name}")


def read(kind: str, name: str, root: Path | None = None) -> bytes:
    """An official file's bytes from the cache, checked against its hash."""
    f = _find(kind, name)
    p = _path(kind, f.name, root)
    if not p.exists():
        raise SourceError(f"{p} is not in the cache: run `normata fetch` first")
    data = p.read_bytes()
    if _sha256(data) != f.sha256:
        raise SourceError(f"{p} does not match its recorded SHA-256: run `normata fetch` again")
    return data


def path(kind: str, name: str, root: Path | None = None) -> Path:
    """The cached file's path, after checking its hash."""
    read(kind, name, root)
    return _path(kind, _find(kind, name).name, root)


def names(kind: str) -> list[str]:
    return sorted(f.name for p in packages() if p.kind == kind for f in p.files)
