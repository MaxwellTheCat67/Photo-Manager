from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Callable, Iterable, Iterator

from PIL import Image, UnidentifiedImageError
from pillow_heif import register_heif_opener

register_heif_opener()

SUPPORTED_IMAGE_FORMATS = {
    "AVIF",
    "BMP",
    "GIF",
    "HEIF",
    "ICO",
    "JPEG",
    "PNG",
    "TIFF",
    "WEBP",
}


@dataclass(frozen=True)
class PhotoFile:
    path: Path
    archive_path: str


@dataclass(frozen=True)
class FolderDuplicate:
    duplicate_path: Path
    keeper_path: Path
    signature: bytes


class NoSupportedPhotosError(ValueError):
    """Raised when the selected items contain no readable photos."""


def _walk_error(error: OSError) -> None:
    raise error


def _walk_folder(folder: Path, *, topdown: bool = False):
    for current, directories, files in os.walk(folder, topdown=topdown, onerror=_walk_error):
        directories.sort(key=str.casefold)
        files.sort(key=str.casefold)
        yield Path(current), directories, files


def iter_folder_files(folder: Path) -> Iterator[PhotoFile]:
    root = folder.resolve()
    pending = [iter(sorted(root.iterdir(), key=lambda path: path.name.casefold()))]
    while pending:
        try:
            path = next(pending[-1])
        except StopIteration:
            pending.pop()
            continue
        if path.is_symlink():
            continue
        if path.is_dir():
            pending.append(iter(sorted(path.iterdir(), key=lambda child: child.name.casefold())))
        elif path.is_file():
            yield PhotoFile(path=path, archive_path=path.relative_to(root).as_posix())


def collect_folder_files(folder: Path) -> Iterator[PhotoFile]:
    return iter_folder_files(folder)


def count_folder_files(folder: Path) -> int:
    return sum(1 for _photo in iter_folder_files(folder))


def is_supported_image(path: Path) -> bool:
    try:
        with Image.open(path) as image:
            if image.format not in SUPPORTED_IMAGE_FORMATS:
                return False
            image.verify()
        return True
    except (Image.DecompressionBombError, OSError, SyntaxError, UnidentifiedImageError, ValueError):
        return False


def _safe_archive_path(filename: str) -> str | None:
    normalized = filename.replace("\\", "/")
    parts = normalized.split("/")
    if (
        not normalized
        or normalized.startswith("/")
        or any(part in {"", ".", ".."} for part in parts)
        or ":" in parts[0]
        or any("\x00" in part for part in parts)
    ):
        return None
    return str(PurePosixPath(*parts))


def _file_hash(path: Path) -> bytes:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.digest()


def _is_within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _add_symlink(signature: "hashlib._Hash", path: Path, name: str) -> None:
    signature.update(b"L\0")
    signature.update(os.fsencode(name))
    signature.update(b"\0")
    signature.update(os.fsencode(os.readlink(path)))


def _build_folder_signatures(
    connection: sqlite3.Connection,
    root: Path,
    on_file: Callable[[Path], bytes],
    excluded_paths: set[Path] | None = None,
    excluded_directory: Path | None = None,
) -> None:
    excluded = {path.resolve() for path in excluded_paths or set()}

    for current, directories, filenames in _walk_folder(root, topdown=False):
        if excluded_directory is not None:
            if _is_within(current, excluded_directory):
                continue
            directories[:] = [
                name for name in directories if not _is_within(current / name, excluded_directory)
            ]

        signature = hashlib.sha256()
        entry_count = 0

        for filename in filenames:
            path = current / filename
            if path.resolve() in excluded:
                continue
            if path.is_symlink():
                _add_symlink(signature, path, filename)
                entry_count += 1
                continue

            file_digest = on_file(path)
            signature.update(b"F\0")
            signature.update(os.fsencode(filename))
            signature.update(b"\0")
            signature.update(file_digest)
            entry_count += 1

        for directory in directories:
            child = current / directory
            if child.is_symlink():
                _add_symlink(signature, child, directory)
                entry_count += 1
                continue

            child_row = connection.execute(
                "SELECT signature, entry_count FROM directories WHERE path = ?",
                (os.path.normcase(str(child)),),
            ).fetchone()
            if child_row is None:
                raise OSError(f"Could not index folder: {child}")
            signature.update(b"D\0")
            signature.update(os.fsencode(directory))
            signature.update(b"\0")
            signature.update(child_row[0])
            entry_count += 1 + child_row[1]

        connection.execute(
            "INSERT OR REPLACE INTO directories(path, signature, entry_count) VALUES (?, ?, ?)",
            (os.path.normcase(str(current)), signature.digest(), entry_count),
        )


def _path_depth(path: Path) -> int:
    return len(path.parts)


def _paths_overlap(first: Path, second: Path) -> bool:
    return _is_within(first, second) or _is_within(second, first)


def _find_duplicate_folders(
    connection: sqlite3.Connection,
    roots: list[Path],
) -> list[FolderDuplicate]:
    duplicates: list[FolderDuplicate] = []
    allow_root_matches = len(roots) > 1
    signatures = connection.execute(
        "SELECT signature FROM directories WHERE entry_count > 0 "
        "GROUP BY signature HAVING COUNT(*) > 1"
    ).fetchall()

    for (signature,) in signatures:
        rows = connection.execute(
            "SELECT path FROM directories WHERE signature = ? ORDER BY path COLLATE NOCASE, path",
            (signature,),
        ).fetchall()
        candidates = [Path(row[0]) for row in rows]
        candidates = [
            candidate
            for candidate in candidates
            if allow_root_matches or candidate not in roots
        ]
        accepted: list[Path] = []
        keeper: Path | None = None
        for candidate in sorted(candidates, key=lambda path: (_path_depth(path), str(path).casefold())):
            if any(_paths_overlap(candidate, existing) for existing in accepted):
                continue
            if keeper is None:
                keeper = candidate
            else:
                duplicates.append(FolderDuplicate(candidate, keeper, signature))
            accepted.append(candidate)

    duplicates.sort(key=lambda duplicate: _path_depth(duplicate.duplicate_path), reverse=True)
    duplicate_paths = [duplicate.duplicate_path for duplicate in duplicates]
    return [
        duplicate
        for duplicate in duplicates
        if not any(
            duplicate.duplicate_path != parent and _is_within(duplicate.duplicate_path, parent)
            for parent in duplicate_paths
        )
    ]


def _claim_archive_path(connection: sqlite3.Connection, filename: str) -> str:
    path = PurePosixPath(filename)
    suffix = path.suffix
    stem = path.name[: -len(suffix)] if suffix else path.name
    version = 1

    while True:
        candidate = filename if version == 1 else str(path.with_name(f"{stem} ({version}){suffix}"))
        try:
            connection.execute(
                "INSERT INTO archive_paths(path_key) VALUES (?)",
                (candidate.casefold(),),
            )
            return candidate
        except sqlite3.IntegrityError:
            version += 1


def create_clean_archive(
    files: Iterable[PhotoFile],
    output_path: Path,
    folder_roots: Iterable[Path] = (),
    duplicate_folders: list[FolderDuplicate] | None = None,
) -> dict[str, int]:
    destination = output_path.resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    roots = list(dict.fromkeys(folder.resolve() for folder in folder_roots))
    for index, root in enumerate(roots):
        if not root.is_dir():
            raise NotADirectoryError(f"Folder no longer exists: {root}")
        if any(_paths_overlap(root, other) for other in roots[:index]):
            raise ValueError("Choose folders that do not overlap or contain one another.")

    stats = {"received": 0, "kept": 0, "duplicates": 0, "skipped": 0}
    temporary_archive: Path | None = None

    try:
        with tempfile.NamedTemporaryFile(
            prefix="photo-cleaner-",
            suffix=".zip.tmp",
            dir=destination.parent,
            delete=False,
        ) as temporary_file:
            temporary_archive = Path(temporary_file.name)

        with tempfile.TemporaryDirectory(prefix="photo-cleaner-index-") as index_directory:
            connection = sqlite3.connect(Path(index_directory) / "index.sqlite3")
            try:
                connection.execute("PRAGMA journal_mode = OFF")
                connection.execute("PRAGMA synchronous = OFF")
                connection.execute("PRAGMA temp_store = FILE")
                connection.executescript(
                    "CREATE TABLE files ("
                    "sequence INTEGER PRIMARY KEY, path TEXT NOT NULL, archive_path TEXT NOT NULL, "
                    "digest BLOB NOT NULL, is_image INTEGER NOT NULL);"
                    "CREATE TABLE directories (path TEXT PRIMARY KEY, signature BLOB NOT NULL, entry_count INTEGER NOT NULL);"
                    "CREATE TABLE seen_hashes (digest BLOB PRIMARY KEY);"
                    "CREATE TABLE archive_paths (path_key TEXT PRIMARY KEY);"
                )
                sequence = 0

                for photo in files:
                    stats["received"] += 1
                    archive_path = _safe_archive_path(photo.archive_path)
                    if archive_path is None or photo.path.is_symlink():
                        stats["skipped"] += 1
                        continue
                    try:
                        if not is_supported_image(photo.path):
                            stats["skipped"] += 1
                            continue
                        digest = _file_hash(photo.path)
                    except OSError:
                        stats["skipped"] += 1
                        continue
                    sequence += 1
                    connection.execute(
                        "INSERT INTO files VALUES (?, ?, ?, ?, 1)",
                        (sequence, str(photo.path.resolve()), archive_path, digest),
                    )

                excluded_paths = {destination, temporary_archive}
                for root in roots:
                    archive_prefix = root.name if len(roots) > 1 else ""

                    def index_file(path: Path, selected_root: Path = root, prefix: str = archive_prefix) -> bytes:
                        nonlocal sequence
                        stats["received"] += 1
                        digest = _file_hash(path)
                        supported = is_supported_image(path)
                        relative = path.relative_to(selected_root).as_posix()
                        archive_name = f"{prefix}/{relative}" if prefix else relative
                        sequence += 1
                        connection.execute(
                            "INSERT INTO files VALUES (?, ?, ?, ?, ?)",
                            (
                                sequence,
                                str(path.resolve()),
                                archive_name,
                                digest,
                                int(supported),
                            ),
                        )
                        return digest

                    _build_folder_signatures(
                        connection,
                        root,
                        index_file,
                        excluded_paths=excluded_paths,
                        excluded_directory=Path(index_directory),
                    )

                connection.commit()
                if duplicate_folders is not None:
                    duplicate_folders.extend(_find_duplicate_folders(connection, roots))

                with zipfile.ZipFile(temporary_archive, "w", compression=zipfile.ZIP_STORED) as archive:
                    cursor = connection.execute(
                        "SELECT path, archive_path, digest, is_image FROM files ORDER BY sequence"
                    )
                    for source_path, archive_name, digest, is_image in cursor:
                        if not is_image:
                            stats["skipped"] += 1
                            continue
                        claimed_path = _claim_archive_path(connection, archive_name)
                        inserted = connection.execute(
                            "INSERT OR IGNORE INTO seen_hashes(digest) VALUES (?)",
                            (digest,),
                        ).rowcount
                        if not inserted:
                            stats["duplicates"] += 1
                            connection.execute(
                                "DELETE FROM archive_paths WHERE path_key = ?",
                                (claimed_path.casefold(),),
                            )
                            continue
                        archive.write(source_path, claimed_path)
                        stats["kept"] += 1

                if stats["kept"] == 0:
                    raise NoSupportedPhotosError("No readable photos were found in that selection.")
                os.replace(temporary_archive, destination)
                return stats
            finally:
                connection.close()
    except Exception:
        if temporary_archive is not None:
            temporary_archive.unlink(missing_ok=True)
        raise


def _folder_signature(folder: Path) -> bytes:
    with tempfile.TemporaryDirectory(prefix="photo-cleaner-check-") as index_directory:
        connection = sqlite3.connect(Path(index_directory) / "index.sqlite3")
        try:
            connection.execute(
                "CREATE TABLE directories (path TEXT PRIMARY KEY, signature BLOB NOT NULL, entry_count INTEGER NOT NULL)"
            )
            _build_folder_signatures(connection, folder, _file_hash)
            row = connection.execute(
                "SELECT signature FROM directories WHERE path = ?",
                (os.path.normcase(str(folder.resolve())),),
            ).fetchone()
            if row is None:
                raise OSError(f"Could not verify folder: {folder}")
            return row[0]
        finally:
            connection.close()


def delete_duplicate_folders(duplicates: Iterable[FolderDuplicate]) -> dict[str, list[str] | int]:
    result: dict[str, list[str] | int] = {"deleted": 0, "skipped": []}
    skipped = result["skipped"]
    assert isinstance(skipped, list)

    for duplicate in duplicates:
        path = duplicate.duplicate_path
        keeper = duplicate.keeper_path
        try:
            if not path.is_dir() or path.is_symlink() or not keeper.is_dir():
                skipped.append(f"Folder changed or is no longer available: {path}")
                continue
            if _folder_signature(path) != duplicate.signature or _folder_signature(keeper) != duplicate.signature:
                skipped.append(f"Folder contents changed since scanning: {path}")
                continue
            shutil.rmtree(path)
            result["deleted"] = int(result["deleted"]) + 1
        except PermissionError:
            skipped.append(f"Permission denied while deleting: {path}")
        except OSError as error:
            skipped.append(f"Could not delete {path}: {error}")

    return result