"""Build small .docx files for tests."""
import io
import subprocess
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image

from preprint_helper.check import document
from preprint_helper.check.registry import Config, run_checks

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
VALIDATOR = Path(__file__).parent / "vendor" / "docx_skill" / "office" / "validate.py"

TYPES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
         '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
         '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
         '<Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType='
         '"application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/></Relationships>')


def run(text):
    return f'<w:r><w:t xml:space="preserve">{escape(text)}</w:t></w:r>'


def make_docx(path, paragraphs):
    """Each paragraph is plain text, or raw XML starting with '<'."""
    body = "".join(p if p.startswith("<w:p") else f"<w:p>{p if p.startswith('<') else run(p)}</w:p>"
                   for p in paragraphs)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", TYPES)
        z.writestr("_rels/.rels", RELS)
        z.writestr("word/document.xml", f'<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>')
    return Path(path)


LOREM = ("lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor incididunt ut labore et "
         "dolore magna aliqua enim ad minim veniam quis nostrud exercitation ullamco laboris nisi aliquip ex ea "
         "commodo consequat duis aute irure in reprehenderit voluptate velit esse cillum fugiat nulla pariatur "
         "excepteur sint occaecat cupidatat non proident sunt culpa qui officia deserunt mollit anim id est").split()
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"


def lorem(sentences, start=0):
    """Filler text that is the same on every run."""
    out = []
    for n in range(sentences):
        words = [LOREM[(start + n * 13 + i * 7) % len(LOREM)] for i in range(9 + (start + n) % 8)]
        out.append(" ".join(words).capitalize() + ".")
    return " ".join(out)


def picture(n):
    return (f'<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="5486400" cy="2743200"/>'
            f'<wp:docPr id="{n}" name="Picture {n}"/><a:graphic xmlns:a="{A}"><a:graphicData uri="{PIC}">'
            f'<pic:pic xmlns:pic="{PIC}"><pic:nvPicPr><pic:cNvPr id="{n}" name="figure{n}.png"/><pic:cNvPicPr/>'
            f'</pic:nvPicPr><pic:blipFill><a:blip r:embed="rId{n + 1}"/><a:stretch><a:fillRect/></a:stretch>'
            f'</pic:blipFill><pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="5486400" cy="2743200"/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic>'
            f'</wp:inline></w:drawing></w:r>')


def make_manuscript(path, corrected=False):
    """A whole manuscript of filler text with three figures.

    Unless corrected, it holds one error for each kind of check that the tests name.
    """
    def fix(wrong, right):
        return right if corrected else wrong

    paragraphs = [
        "Lorem ipsum dolor sit amet in consectetur adipiscing elit",
        "Anna B Lorem1, Carl D Ipsum2, Eva F Dolor1",
        "1 Department of Lorem, University of Ipsum",
        "2 Institute of Dolor, Sit Amet",
        "Abstract",
        lorem(8),
        "INTRODUCTION",
        lorem(10, 3), lorem(9, 17), lorem(10, 31),
        "METHODS",
        "Tempor incididunt", lorem(9, 5), lorem(8, 23),
        "Labore et dolore", lorem(10, 9),
        "RESULTS",
        "Magna aliqua in Ipsm1 cohorts",
        f"{lorem(5, 2)} Magna aliqua rose in the Ipsm1 cohort (Fig. 1a) and nostrud exercitation fell "
        f"({fix('Fig. 1e', 'Fig. 1b')}). {lorem(4, 12)} Ullamco laboris did not change in the {fix('Ispm1', 'Ipsm1')} "
        f"cohort (Fig. 1c, F(1,20) = {fix('1.00', '15.00')}, p = 0.001). The Ipsm1 cohort kept its commodo consequat "
        f"(Fig. 1d). {lorem(4, 40)}",
        picture(1),
        "Figure 1. Lorem ipsum in the first cohort. (a) Magna aliqua by day. (b) Nostrud exercitation by day. "
        "(c) Ullamco laboris by group. (d) Commodo consequat by group.",
        lorem(12, 14), lorem(12, 36),
        "Reprehenderit voluptate",
        f"{lorem(5, 7)} Reprehenderit voluptate was higher (Fig. 2a), and so was cillum fugiat (Fig. 2b). "
        f"{lorem(4, 19)} Nulla pariatur was lower (Fig. 2c), unlike occaecat cupidatat (Fig. 2d). {lorem(5, 28)}",
        picture(2),
        f"Figure 2. Dolor sit amet in the second cohort. (a) Reprehenderit voluptate. (b) Cillum fugiat. "
        f"({fix('a', 'c')}) Nulla pariatur. (d) Occaecat cupidatat.",
        lorem(12, 25), lorem(12, 47),
        "Culpa qui officia",
        f"{lorem(5, 4)} Culpa officia was unchanged ({fix('Fig 3a', 'Fig. 3a')}) and deserunt mollit rose (Fig. 3b). "
        f"{lorem(4, 33)} The same held for every other measure (Fig. S1a). {lorem(5, 50)}",
        picture(3),
        "Figure 3. Consectetur adipiscing in the third cohort. (a) Culpa officia. (b) Deserunt mollit.",
        "DISCUSSION",
        lorem(10, 6), lorem(9, 21), lorem(10, 44),
        "References",
        "1. Lorem A, Ipsum B. Dolor sit amet consectetur. J Lorem. 2019;12:101-110.",
        "2. Dolor C, Amet D. Adipiscing elit sed do eiusmod. Ipsum Rev. 2020;4:22-31.",
        "3. Tempor E, Labore F. Incididunt ut labore et dolore. J Lorem. 2018;9:5-14.",
        "4. Magna G, Aliqua H. Enim ad minim veniam. Dolor Lett. 2021;30:400-409.",
        fix("5. Dolor C, Amet D. Adipiscing elit sed do eiusmod. Ipsum Rev. 2020;4:22-31.",
            "5. Nostrud I, Ullamco J. Laboris nisi ut aliquip. Ipsum Rev. 2017;2:77-85."),
        "6. Duis K, Aute L. Irure dolor in reprehenderit. J Lorem. 2022;15:1-9.",
    ]
    body = "".join(f"<w:p>{p if p.startswith('<') else run(p)}</w:p>" for p in paragraphs)
    image = io.BytesIO()
    Image.new("RGB", (900, 450), "navy").save(image, "PNG")
    rels = "".join(f'<Relationship Id="rId{n + 1}" Type="{R}/image" Target="media/image{n}.png"/>' for n in (1, 2, 3))
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", TYPES.replace("<Override", '<Default Extension="png" ContentType="image/png"/><Override'))
        z.writestr("_rels/.rels", RELS)
        z.writestr("word/_rels/document.xml.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{rels}</Relationships>')
        z.writestr("word/document.xml", f'<w:document xmlns:w="{W}" xmlns:r="{R}" xmlns:wp="{WP}"><w:body>{body}</w:body></w:document>')
        for n in (1, 2, 3):
            z.writestr(f"word/media/image{n}.png", image.getvalue())
    return Path(path)


def check(path, only=None, **config):
    """[(check id, anchor text, suggestion), ...]"""
    doc = document.load(path)
    found = run_checks(doc, Config(**config))
    return [(f.check, doc.text(f.span), f.suggestion) for f in found if only is None or f.check in only]


def validate(path, original):
    r = subprocess.run([sys.executable, str(VALIDATOR), str(path), "--original", str(original)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert r.returncode == 0, r.stdout + r.stderr
