"""Path scope rules: touches normalization and overlap detection."""
from collections.abc import Iterable

WHOLE_REPO = ""


def normalize(path: str) -> str:
    """Repository-relative, forward-slash, no leading './' or trailing '/'."""
    value = path.strip().replace("\\", "/")
    while True:
        value = value.lstrip("/")
        if not value.startswith("./"):
            break
        value = value[2:]
    return value.rstrip("/")


def is_safe(path: str) -> bool:
    """Reject absolute paths, drive letters and parent traversal."""
    value = path.strip().replace("\\", "/")
    if value.startswith("/") or (len(value) > 1 and value[1] == ":"):
        return False
    return ".." not in value.split("/")


def effective_touches(touches: Iterable[str], component: str) -> list[str]:
    """Declared touches, else the component directory, else the whole repository."""
    cleaned = [normalize(t) for t in touches if normalize(t)]
    if cleaned:
        return cleaned
    comp = normalize(component)
    return [comp] if comp and comp != "root" else [WHOLE_REPO]


def _overlaps(a: str, b: str) -> bool:
    if a == WHOLE_REPO or b == WHOLE_REPO:
        return True
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def overlap(first: Iterable[str], second: Iterable[str]) -> list[str]:
    """Paths of `first` that collide with any path of `second`."""
    other = list(second)
    return sorted({a for a in first if any(_overlaps(a, b) for b in other)})
