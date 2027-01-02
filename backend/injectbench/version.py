"""Which code the API is running: it does not reload, so it may be older than the files."""
import subprocess
from pathlib import Path

PACKAGE = Path(__file__).parent


def commit():
    """The commit, -dirty if files differed from it; None without git."""
    try:
        result = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=PACKAGE, capture_output=True, text=True)
    except OSError:
        return None
    return result.stdout.strip() or None


def source_time():
    """When the code of the package last changed (a pull or an edit)."""
    return max(path.stat().st_mtime for path in PACKAGE.rglob("*.py"))


VERSION = commit()  # saved in every report: what made it
STARTED = source_time()
