# Stillroom Photo Cleaner

A Windows desktop app for selecting individual photos or a folder (including nested folders), removing byte-for-byte duplicates, and saving the cleaned originals as a ZIP. Photos are processed locally and their quality is not changed. JPEG, PNG, WebP, TIFF, BMP, GIF, HEIC/HEIF, and AVIF images are supported.

## Run on Windows

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

The first copy of each identical file is kept; visually similar but different photos are not treated as duplicates. Unsupported or unreadable files are skipped. Folder scans are lazy, file contents are hashed in chunks, and the temporary SQLite index keeps the collection's fingerprints off the Python heap.

After saving the ZIP, the app can offer to permanently delete folders with exactly matching relative paths, filenames, and file contents. It asks for confirmation first and rechecks both folders before removal. This deletion cannot be undone; if Windows denies access, the app reports the affected folder instead of bypassing permissions.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pip install pytest
.\.venv\Scripts\python.exe -m pytest -q
```