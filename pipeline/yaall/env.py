"""Explicit local configuration; no upward search through shared folders."""
import os
from pathlib import Path
from pathlib import PureWindowsPath


def safe_local_path(value: str | Path) -> Path:
    """Reject unavailable drives before any filesystem resolution touches them."""
    text = str(value)
    windows = PureWindowsPath(text)
    if windows.drive.casefold() == 'd:' or text.startswith(('\\\\', '//')):
        raise ValueError('D: and network/device paths are forbidden')
    if windows.drive and windows.drive.casefold() != 'c:':
        raise ValueError('Only local C: paths are supported on Windows')
    path = Path(os.path.abspath(Path(value).expanduser()))
    # Reject all reparse traversal, including chains, before touching descendants.
    for parent in reversed((path, *path.parents)):
        if parent.is_symlink() or parent.is_junction():
            raise ValueError('Symlink and junction paths are not supported')
    return path


def validate_data_dir(value: str | Path) -> Path:
    if any(part.casefold().startswith('onedrive') for part in PureWindowsPath(str(value)).parts):
        raise ValueError('Data storage must be outside OneDrive')
    path = safe_local_path(value)
    if any(part.casefold().startswith('onedrive') for part in path.parts):
        raise ValueError('Data storage must be outside OneDrive')
    return path


def data_dir() -> Path:
    configured = os.environ.get('YAALL_DATA_DIR', str(Path.home() / 'yaall-data'))
    return validate_data_dir(configured)


def load_env_local(start: Path) -> dict[str, str]:
    start = safe_local_path(start)
    candidate = safe_local_path(start / '.env.local' if start.is_dir() else start)
    validate_data_dir(candidate.parent)
    if candidate.name != '.env.local':
        raise ValueError('Credentials require an explicit .env.local outside the repository')
    if any((parent / '.git').exists() for parent in candidate.parents):
        raise ValueError('Credentials must be outside a repository')
    if not candidate.is_file():
        return {}
    env = {}
    for line in candidate.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        env[key.strip()] = value.strip().strip('"').strip("'")
    return env


def token_for(service: str, path: Path | None = None) -> str:
    key = f"YANDEX_{service.upper()}_TOKEN"
    local = load_env_local(path if path is not None else data_dir() / ".env.local")
    values = {value for value in (os.environ.get(key), local.get(key)) if value}
    if len(values) != 1:
        raise ValueError("Missing or conflicting service credentials")
    return values.pop()
