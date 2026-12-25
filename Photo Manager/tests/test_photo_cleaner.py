import zipfile
from pathlib import Path

import pytest
from PIL import Image

from photo_cleaner import (
    NoSupportedPhotosError,
    PhotoFile,
    collect_folder_files,
    create_clean_archive,
    delete_duplicate_folders,
)


def write_png(path: Path, color: tuple[int, int, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (2, 2), color).save(path, format="PNG")


def test_removes_exact_duplicates_and_preserves_nested_paths(tmp_path: Path):
    first = tmp_path / "first.png"
    duplicate = tmp_path / "duplicate.png"
    unique = tmp_path / "sunset.png"
    write_png(first, (25, 90, 55))
    duplicate.write_bytes(first.read_bytes())
    write_png(unique, (200, 70, 40))
    output = tmp_path / "cleaned.zip"

    stats = create_clean_archive(
        [
            PhotoFile(first, "trip/day-one/portrait.png"),
            PhotoFile(duplicate, "trip/backup/portrait-copy.png"),
            PhotoFile(unique, "trip/day-two/sunset.png"),
        ],
        output,
    )

    assert stats == {"received": 3, "kept": 2, "duplicates": 1, "skipped": 0}
    with zipfile.ZipFile(output) as archive:
        assert archive.namelist() == ["trip/day-one/portrait.png", "trip/day-two/sunset.png"]


def test_folder_collection_includes_nested_files_and_keeps_relative_paths(tmp_path: Path):
    write_png(tmp_path / "album" / "day-one" / "photo.png", (25, 90, 55))
    (tmp_path / "album" / "notes.txt").write_text("skip me", encoding="utf-8")

    photos = collect_folder_files(tmp_path)

    assert [photo.archive_path for photo in photos] == ["album/day-one/photo.png", "album/notes.txt"]


def test_skips_unsupported_files_and_does_not_leave_an_empty_archive(tmp_path: Path):
    invalid = tmp_path / "notes.txt"
    invalid.write_text("not a photo", encoding="utf-8")
    output = tmp_path / "cleaned.zip"

    with pytest.raises(NoSupportedPhotosError):
        create_clean_archive([PhotoFile(invalid, "notes.txt")], output)

    assert not output.exists()


def test_different_photos_with_the_same_archive_name_get_unique_names(tmp_path: Path):
    first = tmp_path / "first.png"
    second = tmp_path / "second.png"
    write_png(first, (25, 90, 55))
    write_png(second, (200, 70, 40))
    output = tmp_path / "cleaned.zip"

    create_clean_archive(
        [PhotoFile(first, "photo.png"), PhotoFile(second, "photo.png")],
        output,
    )

    with zipfile.ZipFile(output) as archive:
        assert archive.namelist() == ["photo.png", "photo (2).png"]


def test_exact_duplicate_folder_tree_is_reported_then_deleted_only_on_request(tmp_path: Path):
    root = tmp_path / "source"
    keeper = root / "Album A"
    duplicate = root / "Album B"
    write_png(keeper / "day" / "photo.png", (25, 90, 55))
    (keeper / "notes.txt").write_text("same note", encoding="utf-8")
    write_png(duplicate / "day" / "photo.png", (25, 90, 55))
    (duplicate / "notes.txt").write_text("same note", encoding="utf-8")
    output = tmp_path / "cleaned.zip"
    duplicates = []

    stats = create_clean_archive([], output, [root], duplicates)

    assert stats["kept"] == 1
    assert len(duplicates) == 1
    assert duplicates[0].duplicate_path == duplicate
    assert duplicate.exists()
    deletion = delete_duplicate_folders(duplicates)
    assert deletion["deleted"] == 1
    assert not duplicate.exists()
    assert keeper.exists()


def test_folder_with_different_content_is_not_marked_as_a_duplicate(tmp_path: Path):
    root = tmp_path / "source"
    first = root / "Album A"
    second = root / "Album B"
    write_png(first / "photo.png", (25, 90, 55))
    write_png(second / "photo.png", (200, 70, 40))
    output = tmp_path / "cleaned.zip"
    duplicates = []

    create_clean_archive([], output, [root], duplicates)

    assert duplicates == []
    assert first.exists()
    assert second.exists()