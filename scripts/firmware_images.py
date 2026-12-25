"""Shared exact release-image validation for firmware helpers."""
import hashlib
from pathlib import Path


def image_paths(directory, recursive=False, names=()):
    paths = directory.rglob('*') if recursive else directory.iterdir()
    return [p for p in paths if (p.suffix in ('.bin', '.ubi')
            and ('factory' in p.name or 'sysupgrade' in p.name))
            or p.name.endswith(('factory.itb', 'sysupgrade.itb')) or p.name in names]


def validate_images(paths, names):
    if len(paths) != len(names) or {p.name for p in paths} != set(names) or any(
            p.is_symlink() or not p.is_file() or not p.stat().st_size for p in paths):
        raise ValueError('unexpected, missing, empty or symlink release images')
    return paths


def collect(targets, profile):
    directory = Path(targets) / profile["target"]
    names = tuple(name for name in profile["images"] if name not in profile.get("external_images", []))
    paths = validate_images(image_paths(directory, names=names), names)
    result = []
    for path in sorted(paths):
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        result.append({"name": path.name, "size": path.stat().st_size,
                       "digest": "sha256:" + digest})
    return result
