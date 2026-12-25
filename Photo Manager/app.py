from __future__ import annotations

import queue
import threading
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from photo_cleaner import (
    FolderDuplicate,
    PhotoFile,
    count_folder_files,
    create_clean_archive,
    delete_duplicate_folders,
)


BACKGROUND = "#F2F4ED"
PANEL = "#FCFCF8"
INK = "#1B2921"
MUTED = "#68746A"
GREEN = "#315D4C"
GREEN_DARK = "#244738"
CORAL = "#DF634A"
LINE = "#D9DED5"


@dataclass(frozen=True)
class FolderSelection:
    path: Path
    file_count: int


def format_bytes(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


class PhotoCleanerApp(ctk.CTk):
    def __init__(self) -> None:
        ctk.set_appearance_mode("light")
        super().__init__()
        self.title("Stillroom | Photo Cleaner")
        self.geometry("980x740")
        self.minsize(780, 640)
        self.configure(fg_color=BACKGROUND)

        self.photos: list[PhotoFile] = []
        self.folders: list[FolderSelection] = []
        self.busy = False
        self.worker_results: queue.Queue[tuple[str, object]] = queue.Queue()

        self._build_interface()
        self.after(100, self._poll_worker_results)

    def _build_interface(self) -> None:
        shell = ctk.CTkFrame(self, fg_color="transparent")
        shell.pack(fill="both", expand=True, padx=38, pady=(22, 18))

        header = ctk.CTkFrame(shell, fg_color="transparent", height=42)
        header.pack(fill="x")
        header.pack_propagate(False)

        brand = ctk.CTkFrame(header, fg_color="transparent")
        brand.pack(side="left", fill="y")
        ctk.CTkLabel(
            brand,
            text="S",
            width=28,
            height=28,
            corner_radius=5,
            fg_color=GREEN,
            text_color="white",
            font=("Georgia", 14, "bold"),
        ).pack(side="left", padx=(0, 9), pady=6)
        ctk.CTkLabel(
            brand,
            text="stillroom",
            text_color=INK,
            font=("Georgia", 18, "bold"),
        ).pack(side="left", pady=6)

        ctk.CTkLabel(
            header,
            text="●  LOCAL FILES ONLY",
            text_color=GREEN,
            font=("Consolas", 10),
        ).pack(side="right", pady=10)
        ctk.CTkFrame(shell, height=1, fg_color=LINE).pack(fill="x", pady=(8, 0))

        intro = ctk.CTkFrame(shell, fg_color="transparent")
        intro.pack(fill="x", pady=(29, 25))
        ctk.CTkLabel(
            intro,
            text="PHOTO TOOL     /     NO. 01",
            text_color=GREEN,
            font=("Consolas", 10),
        ).pack(anchor="w")
        ctk.CTkLabel(
            intro,
            text="Keep the moments.\nLose the repeats.",
            text_color=INK,
            font=("Georgia", 34, "bold"),
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(10, 4))
        ctk.CTkLabel(
            intro,
            text="One tidy archive, with every original folder in its place.",
            text_color=MUTED,
            font=("Segoe UI", 13),
        ).pack(anchor="w")

        content = ctk.CTkFrame(shell, fg_color="transparent")
        content.pack(fill="both", expand=True)
        content.grid_columnconfigure(0, weight=7, uniform="columns")
        content.grid_columnconfigure(1, weight=4, uniform="columns")
        content.grid_rowconfigure(0, weight=1)

        left = ctk.CTkFrame(
            content,
            fg_color=PANEL,
            corner_radius=8,
            border_width=1,
            border_color=LINE,
        )
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 18))
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(3, weight=1)

        ctk.CTkLabel(
            left,
            text="01 / ADD PHOTOS",
            text_color=CORAL,
            font=("Consolas", 10),
        ).grid(row=0, column=0, sticky="w", padx=22, pady=(20, 2))
        self.count_label = ctk.CTkLabel(
            left,
            text="Bring in your collection",
            text_color=INK,
            font=("Segoe UI", 19, "bold"),
        )
        self.count_label.grid(row=1, column=0, sticky="w", padx=22, pady=(0, 15))

        source_box = ctk.CTkFrame(
            left,
            fg_color=BACKGROUND,
            corner_radius=7,
            border_width=1,
            border_color="#B9C5B9",
        )
        source_box.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 14))
        source_box.grid_columnconfigure((0, 1), weight=1)
        ctk.CTkLabel(
            source_box,
            text="Add a batch of photos or walk an entire folder tree.",
            text_color=MUTED,
            font=("Segoe UI", 12),
        ).grid(row=0, column=0, columnspan=2, padx=10, pady=(17, 12))

        self.add_photos_button = ctk.CTkButton(
            source_box,
            text="＋  Choose photos",
            command=self._choose_photos,
            height=39,
            fg_color=GREEN,
            hover_color=GREEN_DARK,
            font=("Segoe UI", 12, "bold"),
        )
        self.add_photos_button.grid(row=1, column=0, sticky="ew", padx=(14, 5), pady=(0, 12))
        self.add_folder_button = ctk.CTkButton(
            source_box,
            text="▱  Choose folder",
            command=self._choose_folder,
            height=39,
            fg_color=PANEL,
            hover_color="#E7ECE3",
            border_width=1,
            border_color="#AAB8AB",
            text_color=INK,
            font=("Segoe UI", 12, "bold"),
        )
        self.add_folder_button.grid(row=1, column=1, sticky="ew", padx=(5, 14), pady=(0, 12))
        ctk.CTkLabel(
            source_box,
            text="Nested folders are included automatically.",
            text_color=MUTED,
            font=("Segoe UI", 10),
        ).grid(row=2, column=0, columnspan=2, padx=10, pady=(0, 14))

        list_header = ctk.CTkFrame(left, fg_color="transparent")
        list_header.grid(row=3, column=0, sticky="new", padx=22, pady=(0, 5))
        list_header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            list_header,
            text="SELECTION",
            text_color=GREEN,
            font=("Consolas", 9),
        ).grid(row=0, column=0, sticky="w")
        self.clear_button = ctk.CTkButton(
            list_header,
            text="Clear",
            width=48,
            height=24,
            command=self._clear_selection,
            fg_color="transparent",
            hover_color="#E7ECE3",
            text_color=MUTED,
            font=("Segoe UI", 10),
        )
        self.clear_button.grid(row=0, column=1, sticky="e")

        self.file_list = ctk.CTkScrollableFrame(
            left,
            fg_color="transparent",
            corner_radius=0,
            scrollbar_button_color="#BFC9BF",
            scrollbar_button_hover_color=GREEN,
        )
        self.file_list.grid(row=4, column=0, sticky="nsew", padx=(14, 8), pady=(0, 8))
        self.file_list.grid_columnconfigure(0, weight=1)

        side = ctk.CTkFrame(content, fg_color=INK, corner_radius=8)
        side.grid(row=0, column=1, sticky="nsew")
        side.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            side,
            text="02 / CLEAN",
            text_color="#DCE98F",
            font=("Consolas", 10),
        ).pack(anchor="w", padx=22, pady=(22, 0))
        ctk.CTkLabel(
            side,
            text="Same file.\nOne copy.",
            text_color="#F4F5EF",
            font=("Georgia", 24, "bold"),
            justify="left",
            anchor="w",
        ).pack(anchor="w", padx=22, pady=(13, 7))
        ctk.CTkLabel(
            side,
            text="File fingerprints find exact copies. Look-alike photos stay untouched.",
            text_color="#C1CCC1",
            font=("Segoe UI", 12),
            wraplength=235,
            justify="left",
            anchor="w",
        ).pack(anchor="w", padx=22, pady=(0, 18))
        ctk.CTkFrame(side, height=1, fg_color="#46574A").pack(fill="x", padx=22, pady=(0, 10))

        for number, detail, accent in (
            ("01", "Exact duplicates removed", "#F0957D"),
            ("02", "Folder structure preserved", "#A9D5AD"),
            ("03", "Original quality kept", "#DCE98F"),
        ):
            row = ctk.CTkFrame(side, fg_color="transparent")
            row.pack(fill="x", padx=22, pady=5)
            ctk.CTkLabel(
                row,
                text=number,
                width=27,
                height=27,
                corner_radius=14,
                fg_color="#34463A",
                text_color=accent,
                font=("Consolas", 9),
            ).pack(side="left", padx=(0, 9))
            ctk.CTkLabel(
                row,
                text=detail,
                text_color="#F1F3EA",
                font=("Segoe UI", 11),
                anchor="w",
            ).pack(side="left", fill="x", expand=True)

        self.clean_button = ctk.CTkButton(
            side,
            text="Clean & save ZIP   ↓",
            command=self._clean_and_save,
            height=47,
            fg_color=CORAL,
            hover_color="#C94F39",
            text_color="white",
            font=("Segoe UI", 13, "bold"),
            state="disabled",
        )
        self.clean_button.pack(fill="x", padx=20, pady=(23, 9))
        self._render_file_list()

        self.progress = ctk.CTkProgressBar(side, mode="indeterminate", height=4, progress_color="#DCE98F")
        self.progress.pack(fill="x", padx=22, pady=(0, 4))
        self.progress.pack_forget()
        self.status_label = ctk.CTkLabel(
            side,
            text="Your files stay on this computer.",
            text_color="#BFC8BD",
            font=("Segoe UI", 10),
            wraplength=250,
            justify="center",
        )
        self.status_label.pack(fill="x", padx=18, pady=(2, 18))

        ctk.CTkLabel(
            shell,
            text="STILLROOM / DESKTOP     ·     MADE FOR A LITTLE MORE ROOM",
            text_color="#788378",
            font=("Consolas", 9),
        ).pack(fill="x", pady=(12, 0))

    def _choose_photos(self) -> None:
        paths = filedialog.askopenfilenames(
            parent=self,
            title="Choose photo files",
            filetypes=[
                ("Photo files", "*.jpg *.jpeg *.png *.webp *.tif *.tiff *.bmp *.gif *.heic *.heif *.avif"),
                ("All files", "*.*"),
            ],
        )
        if not paths:
            return
        self.photos.extend(PhotoFile(Path(path), Path(path).name) for path in paths)
        self._render_file_list()
        self._set_status(f"Added {len(paths):,} file(s). Non-photos will be skipped.")

    def _choose_folder(self) -> None:
        folder = filedialog.askdirectory(parent=self, title="Choose a folder of photos")
        if not folder:
            return
        selected_path = Path(folder).resolve()
        for selection in self.folders:
            try:
                selected_path.relative_to(selection.path)
                overlaps = True
            except ValueError:
                try:
                    selection.path.relative_to(selected_path)
                    overlaps = True
                except ValueError:
                    overlaps = selected_path == selection.path
            if overlaps:
                messagebox.showwarning(
                    "Folder already included",
                    "Choose folders that do not overlap or contain one another.",
                    parent=self,
                )
                return
        self._set_busy(True, "Counting files in the folder tree…")
        threading.Thread(target=self._scan_folder, args=(selected_path,), daemon=True).start()

    def _scan_folder(self, folder: Path) -> None:
        try:
            result: object = FolderSelection(folder, count_folder_files(folder))
        except Exception as error:
            result = error
        self.worker_results.put(("folder", result))

    def _clean_and_save(self) -> None:
        if not (self.photos or self.folders) or self.busy:
            return
        output = filedialog.asksaveasfilename(
            parent=self,
            title="Save cleaned photo archive",
            initialfile="cleaned_photos.zip",
            defaultextension=".zip",
            filetypes=[("ZIP archive", "*.zip")],
        )
        if not output:
            return
        photos = list(self.photos)
        folders = list(self.folders)
        self._set_busy(True, "Checking images and building your archive…")
        threading.Thread(
            target=self._create_archive,
            args=(photos, folders, Path(output)),
            daemon=True,
        ).start()

    def _create_archive(
        self,
        photos: list[PhotoFile],
        folders: list[FolderSelection],
        output: Path,
    ) -> None:
        duplicates: list[FolderDuplicate] = []
        try:
            stats = create_clean_archive(
                photos,
                output,
                folder_roots=[selection.path for selection in folders],
                duplicate_folders=duplicates,
            )
            result: object = (output, stats, duplicates)
        except Exception as error:
            result = error
        self.worker_results.put(("clean", result))

    def _delete_duplicates(self, duplicates: list[FolderDuplicate]) -> None:
        try:
            result: object = delete_duplicate_folders(duplicates)
        except Exception as error:
            result = error
        self.worker_results.put(("delete", result))

    def _poll_worker_results(self) -> None:
        try:
            while True:
                operation, result = self.worker_results.get_nowait()
                self._handle_worker_result(operation, result)
        except queue.Empty:
            pass
        self.after(100, self._poll_worker_results)

    def _handle_worker_result(self, operation: str, result: object) -> None:
        self._set_busy(False)
        if isinstance(result, Exception):
            self._set_status(str(result), error=True)
            return

        if operation == "folder":
            selection = result
            if not isinstance(selection, FolderSelection):
                self._set_status("The selected folder could not be read.", error=True)
                return
            self.folders.append(selection)
            self._render_file_list()
            self._set_status(
                f"Added {selection.file_count:,} file(s) from {selection.path.name} and its subfolders."
            )
            return

        if operation == "delete":
            deletion = result
            if not isinstance(deletion, dict):
                self._set_status("The duplicate folders could not be deleted.", error=True)
                return
            skipped = deletion["skipped"]
            self._set_status(
                f"Permanently deleted {deletion['deleted']} duplicate folder(s)."
                if not skipped
                else f"Deleted {deletion['deleted']} folder(s); {len(skipped)} could not be removed.",
                success=not skipped,
                error=bool(skipped),
            )
            if skipped:
                messagebox.showwarning(
                    "Some folders were not deleted",
                    "Windows denied access or a folder changed. Grant delete permission and run cleanup again if needed.\n\n"
                    + "\n".join(skipped[:5]),
                    parent=self,
                )
            return

        output, stats, duplicates = result
        summary = (
            f"Saved {stats['kept']:,} photos to {output.name}; "
            f"removed {stats['duplicates']:,} exact copies"
            + (f"; skipped {stats['skipped']:,} unsupported files." if stats["skipped"] else ".")
        )
        self._set_status(summary, success=True)
        if duplicates:
            answer = messagebox.askyesno(
                "Permanently delete duplicate folders?",
                f"The ZIP is saved. Found {len(duplicates):,} folders whose names, nested paths, and file contents match exactly.\n\n"
                "Permanently delete the redundant source folders? This cannot be undone.",
                icon="warning",
                parent=self,
            )
            if answer:
                self._set_busy(True, "Rechecking folder contents before deletion…")
                threading.Thread(
                    target=self._delete_duplicates,
                    args=(duplicates,),
                    daemon=True,
                ).start()
            else:
                self._set_status(summary + " Duplicate folders were left in place.", success=True)
        elif self.folders:
            self._set_status(summary + " No identical folder trees found.", success=True)

    def _render_file_list(self) -> None:
        for child in self.file_list.winfo_children():
            child.destroy()

        total_files = len(self.photos) + sum(selection.file_count for selection in self.folders)
        has_selection = bool(self.photos or self.folders)
        self.count_label.configure(text=f"{total_files:,} file(s) selected")
        self.clear_button.configure(state="normal" if has_selection and not self.busy else "disabled")
        self.clean_button.configure(state="normal" if has_selection and not self.busy else "disabled")

        if not has_selection:
            ctk.CTkLabel(
                self.file_list,
                text="Your selection will appear here.",
                text_color="#89938A",
                font=("Segoe UI", 12),
            ).grid(row=0, column=0, sticky="w", padx=8, pady=16)
            return

        row_index = 0
        for photo in self.photos[:7]:
            item = ctk.CTkFrame(self.file_list, fg_color="transparent")
            item.grid(row=row_index, column=0, sticky="ew", padx=5, pady=3)
            item.grid_columnconfigure(0, weight=1)
            name = photo.archive_path
            if len(name) > 48:
                name = "…" + name[-47:]
            ctk.CTkLabel(
                item,
                text=name,
                text_color="#354239",
                font=("Segoe UI", 11),
                anchor="w",
            ).grid(row=0, column=0, sticky="ew", padx=(3, 8), pady=5)
            try:
                size_text = format_bytes(photo.path.stat().st_size)
            except OSError:
                size_text = "unavailable"
            ctk.CTkLabel(
                item,
                text=size_text,
                text_color="#89938A",
                font=("Consolas", 9),
            ).grid(row=0, column=1, sticky="e", padx=3)
            row_index += 1

        for selection in self.folders:
            if row_index >= 7:
                break
            item = ctk.CTkFrame(self.file_list, fg_color="transparent")
            item.grid(row=row_index, column=0, sticky="ew", padx=5, pady=3)
            item.grid_columnconfigure(0, weight=1)
            ctk.CTkLabel(
                item,
                text=f"▱  {selection.path.name}",
                text_color="#354239",
                font=("Segoe UI", 11, "bold"),
                anchor="w",
            ).grid(row=0, column=0, sticky="ew", padx=(3, 8), pady=5)
            ctk.CTkLabel(
                item,
                text=f"{selection.file_count:,} files",
                text_color="#89938A",
                font=("Consolas", 9),
            ).grid(row=0, column=1, sticky="e", padx=3)
            row_index += 1

        shown_files = min(len(self.photos), 7)
        remaining = total_files - shown_files
        if remaining > 0:
            ctk.CTkLabel(
                self.file_list,
                text=f"+ {remaining:,} more file(s)",
                text_color=MUTED,
                font=("Consolas", 10),
            ).grid(row=row_index, column=0, sticky="w", padx=8, pady=(5, 12))

    def _clear_selection(self) -> None:
        if self.busy:
            return
        self.photos.clear()
        self.folders.clear()
        self._render_file_list()
        self._set_status("Your files stay on this computer.")

    def _set_busy(self, busy: bool, message: str = "") -> None:
        self.busy = busy
        has_selection = bool(self.photos or self.folders)
        self.add_photos_button.configure(state="disabled" if busy else "normal")
        self.add_folder_button.configure(state="disabled" if busy else "normal")
        self.clear_button.configure(state="disabled" if busy or not has_selection else "normal")
        self.clean_button.configure(state="disabled" if busy or not has_selection else "normal")
        if busy:
            self.progress.pack(fill="x", padx=22, pady=(0, 4))
            self.progress.start()
            self._set_status(message)
        else:
            self.progress.stop()
            self.progress.pack_forget()

    def _set_status(self, message: str, error: bool = False, success: bool = False) -> None:
        color = "#B94B38" if error else GREEN if success else "#BFC8BD" if self.busy else MUTED
        self.status_label.configure(text=message, text_color=color)


if __name__ == "__main__":
    PhotoCleanerApp().mainloop()