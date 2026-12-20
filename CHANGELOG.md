# Changelog

## 1.0.4 (2026-12-20)

- A "Running title:" line is used as the header of each page and is not printed on the title page.
- A title that runs over two lines is joined into one.
- The author line is found by its affiliation numbers or list of names.
- A correspondence address is printed as one line.

## 1.0.3 (2026-12-20)

- A page that a figure fills is followed by a page of text, so figure pages no longer come
  two in a row while there is body text left.

## 1.0.2 (2026-12-20)

- Figures are placed with the results that describe them. A mention of a later figure in the
  Methods no longer pulls the earlier figures forward with it.
- Citations such as `Figs. 4A, 5A` and `Figs. 3-5` now count for every figure they name.
- A "Figure captions" heading above legends at the end of the manuscript is not printed.
- A figure that is never cited is placed at the end, with a warning.

## 1.0.1 (2026-12-20)

- `Preprint Helper.bat` offers to install the packages the first time it starts.
- The tests build their own manuscript from filler text, so all of them run from a fresh download.

## 1.0.0 (2026-12-20)

First public release.

- `check` finds figure-reference and consistency errors in a Word manuscript and writes a
  copy with a Word comment on each one.
- `format` lays the manuscript out as a two-column preprint PDF, using figure files from a
  folder when given one.
- `Preprint Helper.bat` starts it on Windows by double-click or by dropping a `.docx` on it.
- The landing window says what the tool does, who made it, and that it uses no AI and keeps
  your files on your computer.
- MIT license.
