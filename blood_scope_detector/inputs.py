"""Identify a retail application without interpreting its random seed."""
from pathlib import Path

WEARS: tuple[str, ...] = (
    'factory-new',
    'minimal-wear',
    'field-tested',
    'well-worn',
    'battle-scarred',
)
TEAMS: tuple[str, ...] = ('red', 'blu')


def decimal(text: str) -> int:
    if not text.isascii() or not text.isdecimal():
        raise ValueError(f"expected unsigned decimal digits, got {text!r}")
    return int(text, 10)


def seed_value(text: str) -> int:
    value = decimal(text)
    if value >= 1 << 64:
        raise ValueError("seed exceeds unsigned 64-bit range")
    return value


def steam_tf_dir(steamapps: Path) -> Path | None:
    """Follow Steam's app registration and manifest, not folder-name guesses."""
    from srctools import KeyValError, Keyvalues

    registry = steamapps / 'libraryfolders.vdf'
    if not registry.is_file():
        return None
    try:
        with registry.open(encoding='utf-8-sig') as stream:
            libraries = Keyvalues.parse(stream, registry).find_key('libraryfolders')
        for library in libraries:
            if not library.has_children() or '440' not in library.find_key('apps', or_blank=True):
                continue
            base = Path(library['path']) / 'steamapps'
            manifest = base / 'appmanifest_440.acf'
            with manifest.open(encoding='utf-8-sig') as stream:
                app = Keyvalues.parse(stream, manifest).find_key('AppState')
            return base / 'common' / app['installdir'] / 'tf'
    except (KeyError, KeyValError) as exc:
        raise ValueError(f'invalid Steam registration in {registry}: {exc}') from exc
    return None


def tf_directory(explicit: Path | None) -> Path:
    if explicit is None:
        for root in ('.steam/steam', '.local/share/Steam', '.var/app/com.valvesoftware.Steam/.local/share/Steam'):
            explicit = steam_tf_dir(Path.home() / root / 'steamapps')
            if explicit is not None:
                break
        else:
            raise ValueError('Steam app 440 is not registered; supply --tf-dir')
    path = explicit.expanduser().resolve()
    if not path.is_dir():
        raise ValueError(f'TF2 data directory does not exist: {path}')
    return path
