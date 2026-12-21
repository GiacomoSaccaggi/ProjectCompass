# +----------------------------------------------+
# | PACKAGE VERSION LOOKUP                       |
# +----------------------------------------------+
"""Resolve the application version from installed or checked-out metadata."""

import re
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path


def get_package_version(package_name: str = 'projectcompass') -> str:
    """Return the installed package version, falling back to the repository manifest."""
    try:
        return version(package_name)
    except PackageNotFoundError:
        pyproject_path = Path(__file__).resolve().parent.parent / 'pyproject.toml'
        try:
            pyproject = pyproject_path.read_text(encoding='utf-8')
        except OSError:
            return 'unknown'
        match = re.search(r'^version\s*=\s*["\']([^"\']+)["\']\s*$', pyproject, re.MULTILINE)
        return match.group(1) if match else 'unknown'
