"""Question-and-answer mode, started by "Preprint Helper.bat"."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from . import __version__
from .cli import main as run

ABOUT = "Checks a Word manuscript for figure-reference errors and lays it out as a preprint PDF."
PRIVACY = "No AI. Nothing leaves your computer. Your original file is never changed."
CREDIT = "Created by Jobe Ritchie, PhD"


def _dialog(show) -> str:
    import tkinter
    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    name = show(root)
    root.destroy()
    return name or ""


def pick_file() -> str:
    from tkinter import filedialog
    return _dialog(lambda root: filedialog.askopenfilename(
        parent=root, title="Choose a manuscript", filetypes=[("Word documents", "*.docx")]))


def pick_folder(start: Path) -> str:
    from tkinter import filedialog
    return _dialog(lambda root: filedialog.askdirectory(
        parent=root, title="Choose the folder with your figure files", initialdir=start, mustexist=True))


def ask_figures(start: Path) -> str:
    """The folder of figure files, or "" to use the images in the document."""
    print("\nWhere are the figures?")
    print("  1  In a folder of image files named Figure 1, Figure 2... (best quality)")
    print("  2  In the Word document (Word shrinks images, so these can look blurry)")
    while True:
        answer = input("Type 1 or 2 and press Enter: ").strip()
        if answer == "2":
            return ""
        if answer == "1":
            if folder := pick_folder(start):
                return folder
            print("No folder chosen.")


def free_name(path: Path) -> Path:
    """Never replace an earlier checked copy, which may hold replies to the comments."""
    out, n = path.with_name(f"{path.stem}_checked.docx"), 2
    while out.exists():
        out = path.with_name(f"{path.stem}_checked_{n}.docx")
        n += 1
    return out


def ask_choice() -> str:
    """The landing window: "1" to check, "2" to make the PDF, "" if it was closed."""
    try:
        import tkinter
        from tkinter import font, ttk
        if sys.platform == "win32":     # without this, Windows scales the window up and blurs it
            import ctypes
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(1)
            except (AttributeError, OSError):
                pass
        root = tkinter.Tk()
    except Exception:                   # no display, or Python built without Tk
        return ask_choice_in_console()

    choice = [""]

    def choose(value: str) -> None:
        choice[0] = value
        root.destroy()

    root.title("Preprint Helper")
    root.resizable(False, False)
    size = abs(font.nametofont("TkDefaultFont").actual("size"))
    family = font.nametofont("TkDefaultFont").actual("family")
    em = font.nametofont("TkDefaultFont").measure("m")
    wrap = 34 * em
    frame = ttk.Frame(root, padding=2 * em)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="Preprint Helper", font=(family, size * 2, "bold")).pack(anchor="w")
    ttk.Label(frame, text=ABOUT, wraplength=wrap, justify="left").pack(anchor="w", pady=(em // 2, em))
    ttk.Label(frame, text=PRIVACY, wraplength=wrap, justify="left",
              font=(family, size, "bold")).pack(anchor="w", pady=(0, em + em // 2))
    check = ttk.Button(frame, text="Check for errors", command=lambda: choose("1"))
    check.pack(fill="x", ipady=em // 3)
    ttk.Button(frame, text="Make the preprint PDF", command=lambda: choose("2")).pack(
        fill="x", ipady=em // 3, pady=(em // 2, em + em // 2))
    ttk.Label(frame, text=f"{CREDIT}  \u00b7  version {__version__}", foreground="#555555").pack(anchor="w")
    check.focus_set()
    root.bind("<Escape>", lambda event: root.destroy())
    root.update_idletasks()
    x = (root.winfo_screenwidth() - root.winfo_reqwidth()) // 2
    y = (root.winfo_screenheight() - root.winfo_reqheight()) // 3
    root.geometry(f"+{x}+{y}")
    root.attributes("-topmost", True)
    root.mainloop()
    return choice[0]


def ask_choice_in_console() -> str:
    print(f"Preprint Helper {__version__}\n{ABOUT}\n{PRIVACY}\n{CREDIT}\n")
    print("  1  Check it for errors (writes a copy with Word comments)")
    print("  2  Make the preprint PDF")
    while True:
        answer = input("Type 1 or 2 and press Enter: ").strip()
        if answer in ("1", "2"):
            return answer


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    choice = ask_choice()
    if not choice:
        return 2
    name = args[0] if args and args[0] else pick_file()
    if not name:
        print("No file chosen.")
        return 2
    path = Path(name).resolve()
    if path.suffix.lower() != ".docx" or not path.is_file():
        print(f"{path} is not a .docx file.")
        return 2
    os.chdir(path.parent)       # a preprint-helper.toml beside the manuscript applies
    print(f"\n{path.name}")
    if choice == "1":
        out = free_name(path)
        command = ["check", str(path), "-o", str(out)]
    else:
        out = path.with_name(f"{path.stem}_preprint.pdf")
        command = ["format", str(path), "-o", str(out)]
        if folder := ask_figures(path.parent):
            command += ["--figures", folder]
    print()
    code = run(command)
    if code != 2:               # 1 means that the check found something
        os.startfile(out)
        return 0
    return code


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (EOFError, KeyboardInterrupt):
        sys.exit(2)
