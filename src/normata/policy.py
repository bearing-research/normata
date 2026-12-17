"""Which source decides: how findings against the XSD and against the standard's text become errors or warnings.

The official XSDs and the standards' text disagree in hundreds of places (`normata conflicts`), and which is right is
not settled. normata therefore records every finding with its basis, `xsd` or `text`, and turns it into an error, a
warning or nothing by a policy that can change without touching the checks:

- `decides`: `xsd` (the default: XSD findings are errors, text findings warnings), `text` (the other way round) or
  `both` (every finding is an error);
- overrides, most specific first: `<element id>:<code>`, `<element id>`, `<code>`, `xsd` or `text`, each set to
  `error`, `warning` or `ignore` (for example `010101005:length=error`, `duplicate-key=error`, `text=ignore`).

Notes (where the two differ in kind) are not affected.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

Basis = Literal["xsd", "text"]
Level = Literal["error", "warning", "ignore"]
DECIDES: tuple[str, ...] = ("xsd", "text", "both")
LEVELS: tuple[str, ...] = ("error", "warning", "ignore")
_KEY = re.compile(r"^(?:\d{9}(?::[a-z][a-z-]*)?|[a-z][a-z-]*)$")


class PolicyError(ValueError):
    """A policy that cannot be applied: an unknown source, level or key."""


@dataclass(frozen=True)
class Policy:
    decides: str = "xsd"
    overrides: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.decides not in DECIDES:
            raise PolicyError(f"decides must be one of {', '.join(DECIDES)}, not {self.decides!r}")
        for k, v in self.overrides.items():
            if not _KEY.match(k):
                raise PolicyError(f"{k!r} is not a code, an element id (9 digits) or id:code")
            if v not in LEVELS:
                raise PolicyError(f"{k}: level must be one of {', '.join(LEVELS)}, not {v!r}")

    @classmethod
    def parse(cls, decides: str = "xsd", settings: list[str] | tuple[str, ...] = ()) -> Policy:
        """From `decides` and `KEY=LEVEL` strings, as the command line gives them."""
        out: dict[str, str] = {}
        for s in settings:
            k, sep, v = s.partition("=")
            if not sep:
                raise PolicyError(f"{s!r}: expected KEY=LEVEL")
            out[k.strip()] = v.strip()
        return cls(decides, out)

    def level(self, basis: Basis, code: str, element_id: str | None) -> str:
        keys = [f"{element_id}:{code}", element_id] if element_id else []
        for k in (*keys, code, basis):
            if k in self.overrides:
                return self.overrides[k]
        if self.decides == "both" or self.decides == basis:
            return "error"
        return "warning"

    def describe(self) -> dict:
        return {"decides": self.decides, "overrides": dict(self.overrides)}


DEFAULT = Policy()
