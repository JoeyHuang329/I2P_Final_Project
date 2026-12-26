"""把 SVG 放進 Word 檔裡預留的位置。只用 Python 內建的套件。

    uv run python docs/report/place_figures.py Technical_Report_draft.docx Technical_Report.docx

草稿裡每個位置是一個段落，內容是  [[FIGURE 檔名 寬度公分]]  ，例如 [[FIGURE system 16.0]]。
程式讀取 figures/en/<檔名>.svg，依比例算出高度，換成圖片。改了圖或文字之後，再執行一次就好。

更新網頁版講解裡的圖（直接改寫同一個檔案）：

    uv run python docs/report/place_figures.py docs/report/SPP_Coach_講解.html

Word 2016 之後顯示 SVG；較舊的程式顯示同名的 PNG。PNG 比 SVG 舊時，會用 Edge 或 Chrome 重新產生。
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
SPOT = re.compile(r"\[\[FIGURE\s+([\w-]+)\s+([\d.]+)\]\]")
EMU = 360000                                            # 1 公分
BROWSERS = ("msedge", "chrome", "google-chrome", "chromium", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe")


def size_of(svg: Path) -> tuple[float, float]:
    m = re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', svg.read_text(encoding="utf-8")[:600])
    if m is None:
        raise SystemExit(f"{svg} has no viewBox")
    return float(m[1]), float(m[2])


def png_of(svg: Path) -> Path:
    png = svg.with_suffix(".png")
    if png.is_file() and png.stat().st_mtime >= svg.stat().st_mtime:
        return png
    browser = next((b for b in BROWSERS if shutil.which(b) or Path(b).is_file()), None)
    if browser is None:
        if png.is_file():
            print(f"[figures] no Edge or Chrome found; {png.name} may be older than the SVG")
            return png
        raise SystemExit(f"no Edge or Chrome to make {png.name}")
    w, h = size_of(svg)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        page = Path(tmp) / "page.html"
        page.write_text(f"<!doctype html><meta charset=utf-8><style>body{{margin:0}}svg{{display:block}}</style>{svg.read_text(encoding='utf-8')}", encoding="utf-8")
        subprocess.run([browser, "--headless", "--disable-gpu", "--no-sandbox", "--hide-scrollbars", "--force-device-scale-factor=3", f"--user-data-dir={tmp}/profile",
                        f"--window-size={int(w)},{int(h)}", f"--screenshot={png}", page.as_uri()], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90)
    return png


def drawing(n: int, name: str, cm_w: float, cm_h: float, png_id: str, svg_id: str) -> str:
    cx, cy, label = int(cm_w * EMU), int(cm_h * EMU), escape(name, {'"': "&quot;"})
    return (f'<w:r><w:drawing><wp:inline xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" distT="0" distB="0" distL="0" distR="0">'
            f'<wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="{900 + n}" name="{label}" descr="{label}"/>'
            '<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            '<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            f'<pic:nvPicPr><pic:cNvPr id="{900 + n}" name="{label}"/><pic:cNvPicPr/></pic:nvPicPr>'
            f'<pic:blipFill><a:blip xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:embed="{png_id}">'
            '<a:extLst><a:ext uri="{96DAC541-7B7A-43D3-8B79-37D633B846F1}"><asvg:svgBlip xmlns:asvg="http://schemas.microsoft.com/office/drawing/2016/SVG/main" '
            f'r:embed="{svg_id}"/></a:ext></a:extLst></a:blip><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
            f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
            "</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>")


def refresh_page(page: Path) -> int:
    """把網頁中 <!--FIGURE 檔名-->…<!--/FIGURE--> 之間的圖換成目前的 SVG。"""
    names: list[str] = []

    def fill(m: re.Match) -> str:
        name = m[1]
        svg = next((p for p in (HERE / f"{name}.svg", HERE / "figures" / "zh" / f"{name}.svg") if p.is_file()), None)
        if svg is None:
            raise SystemExit(f"missing figure: {name}.svg")
        text = svg.read_text(encoding="utf-8")
        for i in set(re.findall(r'\bid="([^"]+)"', text)):       # 同一頁有很多張圖，id 不能重複
            text = text.replace(f'id="{i}"', f'id="{name}-{i}"').replace(f"url(#{i})", f"url(#{name}-{i})")
        names.append(name)
        return f"<!--FIGURE {name}-->{text.strip()}<!--/FIGURE-->"

    page.write_text(re.sub(r"<!--FIGURE ([\w-]+)-->.*?<!--/FIGURE-->", fill, page.read_text(encoding="utf-8"), flags=re.S), encoding="utf-8", newline="\n")
    print(f"[figures] {len(names)} figures refreshed in {page}: {', '.join(names)}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Put the SVG figures into the reserved places of a Word file, or refresh them in the HTML page.")
    ap.add_argument("draft", type=Path)
    ap.add_argument("result", type=Path, nargs="?")
    ap.add_argument("--figures", type=Path, default=HERE / "figures" / "en")
    a = ap.parse_args()
    if a.draft.suffix == ".html":
        return refresh_page(a.draft)
    if a.result is None:
        raise SystemExit("give the name of the result, for example Technical_Report.docx")
    if a.draft.resolve() == a.result.resolve():
        raise SystemExit("write to another file: the draft keeps the reserved places")
    with zipfile.ZipFile(a.draft) as z:
        parts = {i.filename: z.read(i) for i in z.infolist() if not i.is_dir()}
    doc = parts["word/document.xml"].decode("utf-8")
    rels, types = parts["word/_rels/document.xml.rels"].decode("utf-8"), parts["[Content_Types].xml"].decode("utf-8")
    placed: list[str] = []

    def fill(m: re.Match) -> str:
        nonlocal rels
        p = m[0]
        spot = SPOT.search("".join(re.findall(r"<w:t(?: [^>]*)?>([^<]*)</w:t>", p)))
        if spot is None:
            return p
        name, width = spot[1], float(spot[2])
        svg = a.figures / f"{name}.svg"
        if not svg.is_file():
            raise SystemExit(f"missing figure: {svg}")
        w, h = size_of(svg)
        n = len(placed) + 1
        for kind, path in (("png", png_of(svg)), ("svg", svg)):
            parts[f"word/media/figure_{name}.{kind}"] = path.read_bytes()
            rels = rels.replace("</Relationships>", f'<Relationship Id="rIdFig{n}{kind}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
                                f'Target="media/figure_{name}.{kind}"/></Relationships>')
        placed.append(name)
        ppr = re.search(r"<w:pPr>.*?</w:pPr>", p, flags=re.S)
        keep = "" if ppr is None else re.sub(r"<w:(?:pBdr>.*?</w:pBdr|spacing [^>]*/|shd [^>]*/)>", "", ppr[0], flags=re.S)
        keep = keep.replace("<w:ind ", '<w:spacing w:before="60" w:after="40" w:line="240" w:lineRule="auto"/><w:ind ', 1)
        return re.match(r"<w:p(?: [^>]*)?>", p)[0] + keep + drawing(n, name, width, width * h / w, f"rIdFig{n}png", f"rIdFig{n}svg") + "</w:p>"

    doc = re.sub(r"<w:p(?: [^>]*)?>(?:(?!</w:p>).)*</w:p>", fill, doc, flags=re.S)
    if not placed:
        raise SystemExit("no [[FIGURE name width]] found")
    for ext, mime in (("png", "image/png"), ("svg", "image/svg+xml")):
        if f'Extension="{ext}"' not in types:
            types = re.sub(r"(<Types[^>]*>)", rf'\1<Default Extension="{ext}" ContentType="{mime}"/>', types, count=1)
    parts |= {"word/document.xml": doc.encode("utf-8"), "word/_rels/document.xml.rels": rels.encode("utf-8"), "[Content_Types].xml": types.encode("utf-8")}
    with zipfile.ZipFile(a.result, "w", zipfile.ZIP_DEFLATED) as z:
        for name in ["[Content_Types].xml", *(n for n in parts if n != "[Content_Types].xml")]:
            z.writestr(name, parts[name])
    print(f"[figures] {len(placed)} figures placed in {a.result}: {', '.join(placed)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
