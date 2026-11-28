import os

def _read_version():
    """Read VERSION from Docker path or local path."""
    for path in ("/app/VERSION", os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "VERSION")):
        if os.path.isfile(path):
            with open(path) as f:
                return f.read().strip()
    return "0.0.0"


VERSION: str = _read_version()
