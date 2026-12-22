"""The app's own version and how versions compare (ADR-056).

Packaged (Pipsphere.exe): `version.txt` next to the bundled resources, written by tools/pip.spec from host/pyproject.toml.
From the repository: host/pyproject.toml itself. Versions are "MAJOR.MINOR.PATCH" with an optional "-pre.release"
tag (1.4.0-beta.2 comes before 1.4.0); anything else is rejected, so a bad manifest can never look "newer".
"""
from __future__ import annotations

import re
from functools import lru_cache

from . import paths

_VERSION = re.compile(r"^v?(\d{1,6})\.(\d{1,6})(?:\.(\d{1,6}))?(?:-([0-9A-Za-z.]{1,40}))?$")


@lru_cache(maxsize=1)
def app_version() -> str:
    try:
        if paths.FROZEN:
            return (paths.resource_root() / "version.txt").read_text(encoding="utf-8").strip() or "0.0.0"
        text = (paths.REPO_ROOT / "host" / "pyproject.toml").read_text(encoding="utf-8")
        m = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
        return m.group(1) if m else "0.0.0"
    except OSError:
        return "0.0.0"


def parse_version(v: str) -> tuple[tuple[int, int, int], tuple[tuple[int, int | str], ...] | None]:
    """(numbers, pre-release parts or None for a release). Raises ValueError on anything else."""
    m = _VERSION.match(str(v).strip())
    if not m:
        raise ValueError(f"not a version: {v!r}")
    nums = (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))
    pre = m.group(4)
    if pre is None:
        return nums, None
    parts: list[tuple[int, int | str]] = []
    for p in pre.split("."):
        if not p:
            raise ValueError(f"not a version: {v!r}")
        parts.append((0, int(p)) if p.isdigit() else (1, p))  # numbers sort before words (semver)
    return nums, tuple(parts)


def compare_versions(a: str, b: str) -> int:
    """-1 if a < b, 0 if equal, 1 if a > b. A pre-release comes before its release."""
    (na, pa), (nb, pb) = parse_version(a), parse_version(b)
    if na != nb:
        return -1 if na < nb else 1
    if pa == pb:
        return 0
    if pa is None:
        return 1
    if pb is None:
        return -1
    return -1 if pa < pb else 1


def is_newer(candidate: str, current: str) -> bool:
    try:
        return compare_versions(candidate, current) > 0
    except ValueError:
        return False
