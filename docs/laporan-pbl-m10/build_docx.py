"""Bangun laporan PBL Minggu 10 versi Word (.docx) dari isi yang sama dengan build.py.

Pemakaian:
    python build_docx.py --map toc-word.json --out Laporan.docx

Struktur mengikuti PDF acuan: sampul, identitas proyek, kata pengantar,
daftar isi, daftar gambar, BAB I, daftar pustaka (tanpa halaman catatan).
Nomor halaman daftar isi/gambar diambil dari hasil render Word (lihat --map).
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor

ROOT = Path(__file__).resolve().parent
IMG = ROOT / "img"

ACCENT = RGBColor(0xA7, 0x19, 0x30)
DARK = RGBColor(0x7D, 0x11, 0x22)
INK = RGBColor(0x23, 0x1A, 0x1C)
MUTED = RGBColor(0x56, 0x43, 0x49)

IDENT = {
    "nama": "Sthyven Reyza Sany",
    "nim": "4332511031",
    "kelas": "RKS 3B — Kelas Malam",
    "prodi": "Rekayasa Keamanan Siber",
    "jurusan": "Teknik Informatika",
    "kampus": "Politeknik Negeri Batam",
    "tahun": "2026",
}
JUDUL = "UMBRELLA STORE: Platform E-Commerce dengan Pusat Operasi Keamanan Berbasis Wazuh"
SUBJUDUL = "Laporan Akhir Project Based Learning — Bagian Awal dan Bab I Pendahuluan"

CONTENT_W = 172  # mm, lebar teks (A4 210 - 19 - 19)

FIGURES = [
    ("1.1", "Arsitektur Umbrella Store dan jalur log keamanan menuju Wazuh", "arsitektur.jpg",
     "Diagram dua jalur: aplikasi toko (kiri-atas) dan pemantauan serta respons defensif (bawah). "
     "Peristiwa autentikasi ditulis sebagai JSON lines lalu dievaluasi rule lokal Wazuh."),
    ("1.2", "Halaman beranda Umbrella Store dengan navigasi radial dan komponen 3D", "shot-home.jpg",
     "Emblem tiga dimensi dirender dengan three.js di belakang kartu produk; hub radial di kiri "
     "merupakan navigasi utama."),
    ("1.3", "Navigasi radial dalam keadaan terbuka", "shot-radial.jpg",
     "Item tersusun pada busur; radius dan jarak sudutnya dihitung ulang mengikuti jumlah item."),
    ("1.4", "Panel masuk dan daftar dengan opsi Google", "final-auth.jpg",
     "Panel merek beranimasi; tombol Google hanya aktif bila kredensial OAuth tersedia (fail closed)."),
    ("1.5", "Konsol SIEM bertema gelap dengan palet merah-hitam", "siem-final.jpg",
     "Konsol lab menampilkan status pipeline; dashboard Wazuh berjalan pada port 8443."),
]

TOC_FRONT = [
    ("Halaman Judul", "i"),
    ("Identitas Proyek", "ii"),
    ("Kata Pengantar", "iii"),
    ("Daftar Isi", "iv"),
    ("Daftar Gambar", "v"),
]
TOC = [
    ("bab1", "BAB I  PENDAHULUAN", 0, "1"),
    ("latar", "1.1  Latar Belakang", 1, "1"),
    ("rumusan", "1.2  Rumusan Masalah", 1, "5"),
    ("tujuan", "1.3  Tujuan", 1, "5"),
    ("manfaat", "1.4  Manfaat", 1, "6"),
    ("pustaka", "Daftar Pustaka", 0, "7"),
]


# --------------------------------------------------------------------------- util
def set_cell_bg(cell, hexfill: str) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hexfill)
    tcPr.append(shd)


def table_borders(table, color="D9C7CB", size=6) -> None:
    tbl = table._tbl
    tblPr = tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), str(size))
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), color)
        borders.append(el)
    tblPr.append(borders)


def cell_margins(table, top=60, bottom=60, left=110, right=110) -> None:
    tblPr = table._tbl.tblPr
    mar = OxmlElement("w:tblCellMar")
    for name, val in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        el = OxmlElement(f"w:{name}")
        el.set(qn("w:w"), str(val))
        el.set(qn("w:type"), "dxa")
        mar.append(el)
    tblPr.append(mar)


def add_field(paragraph, instr: str) -> None:
    run = paragraph.add_run()
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), instr)
    t = OxmlElement("w:t")
    t.text = "1"
    r = OxmlElement("w:r")
    r.append(t)
    fld.append(r)
    run._r.addnext(fld)


def page_number_format(section, fmt: str, start: int | None = None) -> None:
    sectPr = section._sectPr
    pg = sectPr.find(qn("w:pgNumType"))
    if pg is None:
        pg = OxmlElement("w:pgNumType")
        sectPr.append(pg)
    pg.set(qn("w:fmt"), fmt)
    if start is not None:
        pg.set(qn("w:start"), str(start))


def hrule(paragraph, color="A71930", size=18) -> None:
    pPr = paragraph._p.get_or_add_pPr()
    pbdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), str(size))
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), color)
    pbdr.append(bottom)
    pPr.append(pbdr)


MARKUP = re.compile(r"(<b>.*?</b>|<i>.*?</i>)")


def add_runs(p, text: str, size=11, color=INK, font="Georgia") -> None:
    for part in MARKUP.split(text):
        if not part:
            continue
        bold = part.startswith("<b>")
        ital = part.startswith("<i>")
        chunk = part[3:-4] if (bold or ital) else part
        run = p.add_run(chunk)
        run.font.name = font
        run.font.size = Pt(size)
        run.font.color.rgb = color
        run.bold = bold or None
        run.italic = ital or None
        rpr = run._element.get_or_add_rPr()
        rfonts = rpr.find(qn("w:rFonts"))
        if rfonts is None:
            rfonts = OxmlElement("w:rFonts")
            rpr.append(rfonts)
        for attr in ("w:ascii", "w:hAnsi", "w:cs"):
            rfonts.set(qn(attr), font)


def body(doc, text: str, *, size=11, space_after=9, justify=True, indent=0, first_line=0,
         line=17.6, keep_next=False):
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.space_before = Pt(0)
    pf.space_after = Pt(space_after)
    pf.line_spacing = Pt(line)
    pf.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY if justify else WD_ALIGN_PARAGRAPH.LEFT
    if indent:
        pf.left_indent = Mm(indent)
        pf.first_line_indent = Mm(first_line - indent)
    pf.keep_with_next = keep_next
    add_runs(p, text, size=size)
    return p


def heading(doc, text: str, *, level=1, page_break=False, space_before=16, space_after=7,
            size=None, upper=False):
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.space_before = Pt(space_before)
    pf.space_after = Pt(space_after)
    pf.line_spacing = Pt(size * 1.35 if size else 18)
    pf.keep_with_next = True
    if page_break:
        pf.page_break_before = True
    run = p.add_run(text.upper() if upper else text)
    run.font.name = "Segoe UI"
    run.font.size = Pt(size or (16 if level == 1 else 12.6))
    run.font.bold = True
    run.font.color.rgb = DARK
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs"):
        rfonts.set(qn(attr), "Segoe UI")
    return p


def numbered(doc, items, *, size=11, left=8, hang=6, space_after=5, line=17.0):
    for n, item in enumerate(items, 1):
        p = doc.add_paragraph()
        pf = p.paragraph_format
        pf.space_before = Pt(0)
        pf.space_after = Pt(space_after)
        pf.line_spacing = Pt(line)
        pf.left_indent = Mm(left + hang)
        pf.first_line_indent = Mm(-hang)
        pf.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        pf.tab_stops.add_tab_stop(Mm(left + hang))
        add_runs(p, f"{n}.\t{item}", size=size)


def leader_line(doc, label: str, page: str, *, size=10.3, bold=False, indent=0, space_before=0,
                space_after=3, color=INK):
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.space_before = Pt(space_before)
    pf.space_after = Pt(space_after)
    pf.line_spacing = Pt(17)
    pf.left_indent = Mm(indent)
    pf.tab_stops.add_tab_stop(Mm(CONTENT_W), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
    add_runs(p, label, size=size, color=color)
    for run in p.runs:
        run.bold = bold or None
    tab = p.add_run("\t")
    tab.font.size = Pt(size)
    num = p.add_run(page)
    num.font.name = "Segoe UI"
    num.font.size = Pt(size)
    num.font.color.rgb = color
    num.bold = bold or None
    return p


# --------------------------------------------------------------------------- build
def footer(section, *, show_page=True) -> None:
    f = section.footer
    f.is_linked_to_previous = False
    p = f.paragraphs[0]
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = Pt(1)
    hrule(p, color="E7DADC", size=4)
    pPr = p._p.get_or_add_pPr()
    pbdr = pPr.find(qn("w:pBdr"))
    pbdr.remove(pbdr[0])  # ganti garis bawah -> garis atas
    top = OxmlElement("w:top")
    top.set(qn("w:val"), "single")
    top.set(qn("w:sz"), "4")
    top.set(qn("w:space"), "4")
    top.set(qn("w:color"), "E7DADC")
    pbdr.append(top)

    table = f.add_table(rows=1, cols=3, width=Mm(CONTENT_W))
    table.autofit = False
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell_margins(table, 0, 0, 0, 0)
    widths = [58, 56, 58]
    aligns = [WD_ALIGN_PARAGRAPH.LEFT, WD_ALIGN_PARAGRAPH.CENTER, WD_ALIGN_PARAGRAPH.RIGHT]
    for idx, cell in enumerate(table.rows[0].cells):
        cell.width = Mm(widths[idx])
        para = cell.paragraphs[0]
        para.alignment = aligns[idx]
        para.paragraph_format.space_before = Pt(2)
        para.paragraph_format.space_after = Pt(0)
        para.paragraph_format.line_spacing = Pt(11)
        if idx == 1 and show_page:
            add_field(para, "PAGE")
            for run in para.runs:
                run.font.name = "Segoe UI"
                run.font.size = Pt(8.5)
                run.font.color.rgb = RGBColor(0x6F, 0x5C, 0x61)
        else:
            text = ("Laporan PBL · Umbrella Store" if idx == 0
                    else f"{IDENT['nama']} · {IDENT['nim']}")
            run = para.add_run(text)
            run.font.name = "Segoe UI"
            run.font.size = Pt(8.5)
            run.font.color.rgb = RGBColor(0x8A, 0x76, 0x7B)


def cover(doc) -> None:
    def spacer(pt):
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing = Pt(pt)
        return p

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(8)
    p.paragraph_format.line_spacing = 1.0
    p.add_run().add_picture(str(IMG / "umbrella-mark.png"), width=Mm(28))

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = Pt(19)
    r = p.add_run(IDENT["kampus"])
    r.font.name = "Segoe UI"
    r.font.size = Pt(12)
    r.bold = True
    p.add_run().add_break()
    r2 = p.add_run(f"Jurusan {IDENT['jurusan']} — Program Studi {IDENT['prodi']}")
    r2.font.name = "Segoe UI"
    r2.font.size = Pt(9.4)
    r2.font.color.rgb = RGBColor(0x5D, 0x4B, 0x50)

    rule = doc.add_paragraph()
    rule.alignment = WD_ALIGN_PARAGRAPH.CENTER
    rule.paragraph_format.space_before = Pt(10)
    rule.paragraph_format.space_after = Pt(10)
    hrule(rule, size=18)
    # pendekkan garis: set indent kiri/kanan
    rule.paragraph_format.left_indent = Mm(55)
    rule.paragraph_format.right_indent = Mm(55)

    spacer(60)
    for text, spacing in (("LAPORAN AKHIR", 0.3), ("PROJECT BASED LEARNING", 0.18)):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(2)
        p.paragraph_format.line_spacing = Pt(17)
        r = p.add_run(text)
        r.font.name = "Segoe UI"
        r.font.size = Pt(11)
        r.bold = True
        r.font.color.rgb = ACCENT if text == "LAPORAN AKHIR" else DARK
        rPr = r._element.get_or_add_rPr()
        sp = OxmlElement("w:spacing")
        sp.set(qn("w:val"), str(int(spacing * 20)))
        rPr.append(sp)

    spacer(16)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(6)
    p.paragraph_format.line_spacing = Pt(30)
    r = p.add_run(JUDUL)
    r.font.name = "Segoe UI"
    r.font.size = Pt(22)
    r.bold = True
    r.font.color.rgb = INK

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = Pt(16)
    r = p.add_run(SUBJUDUL)
    r.font.name = "Segoe UI"
    r.font.size = Pt(10.6)
    r.font.color.rgb = MUTED

    spacer(54)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = Pt(18)
    r = p.add_run("Disusun oleh")
    r.font.name = "Segoe UI"
    r.font.size = Pt(10.4)
    r.font.color.rgb = MUTED
    p.add_run().add_break()
    r = p.add_run(IDENT["nama"])
    r.font.name = "Segoe UI"
    r.font.size = Pt(12)
    r.bold = True
    r.font.color.rgb = INK
    p.add_run().add_break()
    r = p.add_run(f"NIM {IDENT['nim']} · {IDENT['kelas']}")
    r.font.name = "Segoe UI"
    r.font.size = Pt(10.4)
    r.font.color.rgb = MUTED

    spacer(56)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = Pt(16)
    r = p.add_run(f"{IDENT['kampus']}")
    r.font.name = "Segoe UI"
    r.font.size = Pt(10.5)
    r.bold = True
    p.add_run().add_break()
    r = p.add_run(IDENT["tahun"])
    r.font.name = "Segoe UI"
    r.font.size = Pt(10.5)
    r.bold = True


def identity_section(doc) -> None:
    heading(doc, "Identitas Proyek", level=1, page_break=True, space_before=0, space_after=12)

    rows = [
        ("Judul Proyek", JUDUL),
        ("Pengusul Proyek", "Luki Aswar, M.Pd. — Program Studi Rekayasa Keamanan Siber"),
        ("Manajer Proyek", "Luki Aswar, M.Pd."),
        ("Co-Manajer", "—"),
        ("Klien", "Laboratorium Rekayasa Keamanan Siber, Politeknik Negeri Batam"),
        ("Luaran", "Laporan Akhir, Video Presentasi dan Demo, Poster, Manual Book"),
        ("Repository", "github.com/sthyven/SRS-STORE-SIEM"),
        ("Lingkungan uji", "Docker Compose — storefront :8001, konsol SIEM :8000, dashboard Wazuh :8443"),
    ]
    cap = doc.add_paragraph()
    cap.paragraph_format.space_before = Pt(0)
    cap.paragraph_format.space_after = Pt(4)
    r = cap.add_run("Tabel 1  Identitas proyek PBL")
    r.font.name = "Segoe UI"
    r.font.size = Pt(9.4)
    r.bold = True
    r.font.color.rgb = DARK

    t = doc.add_table(rows=len(rows), cols=2)
    t.alignment = WD_TABLE_ALIGNMENT.LEFT
    t.autofit = False
    table_borders(t)
    cell_margins(t)
    for i, (k, v) in enumerate(rows):
        c0, c1 = t.rows[i].cells
        c0.width = Mm(52)
        c1.width = Mm(CONTENT_W - 52)
        set_cell_bg(c0, "FCF7F8")
        p0 = c0.paragraphs[0]
        p0.paragraph_format.space_after = Pt(0)
        p0.paragraph_format.line_spacing = Pt(14)
        add_runs(p0, f"<b>{k}</b>", size=9.7, color=RGBColor(0x23, 0x1A, 0x1C), font="Segoe UI")
        p1 = c1.paragraphs[0]
        p1.paragraph_format.space_after = Pt(0)
        p1.paragraph_format.line_spacing = Pt(14)
        add_runs(p1, v, size=9.7, font="Segoe UI")

    # Tabel 2
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(14)
    p.paragraph_format.space_after = Pt(4)
    r = p.add_run("Tabel 2  Tim PBL dan pembagian tugas")
    r.font.name = "Segoe UI"
    r.font.size = Pt(9.4)
    r.bold = True
    r.font.color.rgb = DARK

    widths = [10, 34, 27, 34, 67]
    t = doc.add_table(rows=2, cols=5)
    t.alignment = WD_TABLE_ALIGNMENT.LEFT
    t.autofit = False
    table_borders(t)
    cell_margins(t)
    heads = ["No", "Nama", "NIM", "Prodi", "Pembagian tugas"]
    for j, h in enumerate(heads):
        c = t.rows[0].cells[j]
        c.width = Mm(widths[j])
        set_cell_bg(c, "F7ECEE")
        pp = c.paragraphs[0]
        pp.paragraph_format.space_after = Pt(0)
        pp.paragraph_format.line_spacing = Pt(14)
        add_runs(pp, f"<b>{h}</b>", size=9.7, color=DARK, font="Segoe UI")
    vals = [
        "1",
        IDENT["nama"],
        IDENT["nim"],
        IDENT["prodi"],
        "Merancang arsitektur aplikasi dan pipeline log, mengimplementasikan storefront, "
        "autentikasi, kontrol akses berbasis peran, checkout, serta rule deteksi Wazuh; "
        "menyusun dokumentasi dan laporan.",
    ]
    for j, v in enumerate(vals):
        c = t.rows[1].cells[j]
        c.width = Mm(widths[j])
        pp = c.paragraphs[0]
        pp.paragraph_format.space_after = Pt(0)
        pp.paragraph_format.line_spacing = Pt(14)
        add_runs(pp, v, size=9.7, font="Segoe UI")

    # blockquote
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.space_before = Pt(14)
    pf.space_after = Pt(0)
    pf.line_spacing = Pt(15)
    pf.left_indent = Mm(6)
    pf.right_indent = Mm(6)
    pf.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    pPr = p._p.get_or_add_pPr()
    pbdr = OxmlElement("w:pBdr")
    leftb = OxmlElement("w:left")
    leftb.set(qn("w:val"), "single")
    leftb.set(qn("w:sz"), "18")
    leftb.set(qn("w:space"), "6")
    leftb.set(qn("w:color"), "A71930")
    pbdr.append(leftb)
    pPr.append(pbdr)
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), "FDF5F6")
    pPr.append(shd)
    add_runs(p, "Proyek dikerjakan pada satu repositori yang sama antara aplikasi toko dan konsol "
                "pemantauan. Keduanya berjalan sebagai layanan terpisah dengan basis data, port, "
                "dan sesi yang tidak saling bercampur.", size=9.8, font="Segoe UI")


def pengantar(doc) -> None:
    heading(doc, "Kata Pengantar", level=1, page_break=True, space_before=0, space_after=12)
    body(doc, "Puji syukur penulis panjatkan kepada Tuhan Yang Maha Esa karena atas rahmat-Nya "
              f"laporan akhir Project Based Learning (PBL) dengan judul <i>“{JUDUL}”</i> dapat "
              "disusun hingga tahap bagian awal dan Bab I Pendahuluan.")
    body(doc, "Laporan ini disusun sebagai bagian dari pelaksanaan PBL dan salah satu persyaratan "
              "penilaian akhir semester pada Program Studi Rekayasa Keamanan Siber, Jurusan Teknik "
              "Informatika, Politeknik Negeri Batam. Isi laporan menjelaskan konteks permasalahan, "
              "alasan pemilihan solusi, serta capaian yang ingin diraih proyek.")
    body(doc, "Pada kesempatan ini penulis menyampaikan terima kasih kepada dosen pengampu dan "
              "manajer proyek atas arahan mengenai sistematika laporan dan ruang lingkup pekerjaan; "
              "kepada pihak laboratorium yang menyediakan lingkungan uji terisolasi; serta kepada "
              "rekan satu tim atas kerja sama selama perancangan dan pengujian sistem.")
    body(doc, "Penulis menyadari laporan ini masih memiliki keterbatasan, terutama karena beberapa "
              "bagian (metodologi, hasil pengujian rinci, dan pembahasan) belum disusun pada tahap "
              "ini. Karena itu, kritik dan saran yang membangun sangat diharapkan demi penyempurnaan "
              "laporan berikutnya.")
    body(doc, "Akhirnya, penulis berharap laporan ini bermanfaat bagi pembaca yang ingin memahami "
              "penerapan pusat operasi keamanan (SOC) sederhana pada aplikasi e-commerce, serta bagi "
              "pengembangan proyek serupa di lingkungan laboratorium maupun produksi terbatas.")

    for _ in range(2):
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing = Pt(16)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = Pt(17)
    add_runs(p, f"Batam, Desember {IDENT['tahun']}", size=10.2, font="Segoe UI")
    for _ in range(2):
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing = Pt(17)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    p.paragraph_format.space_after = Pt(0)
    add_runs(p, f"<b>{IDENT['nama']}</b>", size=10.2, font="Segoe UI")


def daftar_isi(doc, page_map) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(10)
    p.paragraph_format.page_break_before = True
    hrule(p, size=16)
    r = p.add_run("DAFTAR ISI")
    r.font.name = "Segoe UI"
    r.font.size = Pt(9)
    r.bold = True
    r.font.color.rgb = ACCENT
    rPr = r._element.get_or_add_rPr()
    sp = OxmlElement("w:spacing")
    sp.set(qn("w:val"), "80")
    rPr.append(sp)

    for label, page in TOC_FRONT:
        leader_line(doc, label, page_map.get(label, page), space_after=3)
    for ident, label, level, fallback in TOC:
        leader_line(doc, label, page_map.get(ident, fallback), bold=(level == 0),
                    indent=0 if level == 0 else 7,
                    space_before=6 if level == 0 else 0,
                    color=DARK if level == 0 else INK,
                    size=10.3 if level == 0 else 9.9)


def daftar_gambar(doc, page_map) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(10)
    p.paragraph_format.page_break_before = True
    hrule(p, size=16)
    r = p.add_run("DAFTAR GAMBAR")
    r.font.name = "Segoe UI"
    r.font.size = Pt(9)
    r.bold = True
    r.font.color.rgb = ACCENT
    rPr = r._element.get_or_add_rPr()
    sp = OxmlElement("w:spacing")
    sp.set(qn("w:val"), "80")
    rPr.append(sp)
    for number, caption, _, _ in FIGURES:
        leader_line(doc, f"Gambar {number}  {caption}", page_map.get("fig" + number, "6"), space_after=6)


def figure(doc, number, caption, filename, note, width=None) -> None:
    if width is None:
        width = {"1.1": 165, "1.2": 160, "1.3": 160, "1.4": 145, "1.5": 145}.get(number, 150)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(8)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.line_spacing = 1.0
    p.paragraph_format.keep_with_next = True
    p.add_run().add_picture(str(IMG / filename), width=Mm(width))

    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(12)
    p.paragraph_format.line_spacing = Pt(13.5)
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    add_runs(p, f"<b>Gambar {number}</b> {caption}", size=9.2, font="Segoe UI")
    p.add_run().add_break()
    add_runs(p, note, size=8.7, color=RGBColor(0x7A, 0x66, 0x6B), font="Segoe UI")


def bab1(doc, page_map) -> None:
    heading(doc, "BAB I", level=1, page_break=True, space_before=0, space_after=0, size=15)
    heading(doc, "PENDAHULUAN", level=1, space_before=0, space_after=14, size=15)

    heading(doc, "1.1  Latar Belakang", level=2, space_before=2, space_after=7)
    body(doc, "Perdagangan elektronik telah menjadi kanal utama bagi usaha kecil dan laboratorium "
              "pendidikan untuk menjual produk, menerima pesanan, dan mengelola pembayaran. Bersamaan "
              "dengan itu, permukaan serangan ikut melebar: formulir masuk, unggahan berkas, sesi "
              "pengguna, dan panel administrasi menjadi titik yang paling sering diuji penyerang. "
              "Kategori risiko pada <i>OWASP Top 10</i> — terutama <i>Broken Access Control</i>, "
              "<i>Identification and Authentication Failures</i>, dan <i>Security Misconfiguration</i> "
              "— menunjukkan bahwa kelemahan yang paling sering terjadi justru berada pada lapisan "
              "aplikasi, bukan pada infrastruktur jaringan semata (OWASP Foundation, 2021).")
    body(doc, "Masalah berikutnya muncul setelah serangan terjadi: banyak organisasi kecil tidak "
              "memiliki catatan peristiwa yang cukup untuk menjawab pertanyaan sederhana seperti "
              "“siapa yang mencoba masuk ke akun ini, dari mana, dan kapan?”. Bila log tersebar di "
              "beberapa berkas dan tidak terpusat, investigasi menjadi lambat. NIST SP 800-92 "
              "menegaskan bahwa tata kelola log perlu mencakup penetapan sumber, penyimpanan terpusat, "
              "serta peninjauan berkala agar peristiwa keamanan dapat direkonstruksi (Kent &amp; "
              "Souppaya, 2006). Di sisi lain, <i>Security Information and Event Management</i> (SIEM) "
              "menyatukan pengumpulan, normalisasi, korelasi, dan peringatan sehingga peristiwa dari "
              "berbagai sumber dapat dinilai dalam satu tempat (Wazuh Inc., 2024).")
    body(doc, "Namun, pemantauan saja tidak cukup bila respons yang dipilih berada pada indikator "
              "yang mudah diubah penyerang. Konsep <i>Pyramid of Pain</i> menempatkan <i>hash</i>, "
              "alamat IP, dan nama domain pada lapisan bawah karena dapat diganti dalam hitungan "
              "detik hingga jam, sedangkan <i>Tools, Techniques, and Procedures</i> (TTP) berada di "
              "puncak karena paling mahal untuk diubah (Bianco, 2013). Praktik yang umum terjadi di "
              "laboratorium adalah memblokir alamat IP lalu menganggap masalah selesai; padahal "
              "penyerang dapat kembali dari alamat lain, sementara pengguna sah pada jaringan yang "
              "sama berisiko ikut terdampak.")
    body(doc, "Berangkat dari tiga persoalan tersebut — permukaan serangan aplikasi yang lebar, log "
              "yang tidak terpusat, dan respons yang bertumpu pada indikator murah — proyek ini "
              "membangun dua komponen yang saling melengkapi. Komponen pertama adalah <b>Umbrella "
              "Store</b>, aplikasi toko berbasis FastAPI yang menangani pendaftaran dan masuk (kata "
              "sandi, kode verifikasi email, serta Google OpenID Connect), pengelolaan peran "
              "pembeli/penjual/kurir/admin, katalog, keranjang, checkout, pelacakan pesanan, ulasan, "
              "dan laporan penjualan. Komponen kedua adalah <b>pusat pemantauan berbasis Wazuh</b> "
              "yang mengumpulkan log aplikasi dan log server, mengevaluasinya dengan rule lokal, lalu "
              "menyalurkannya ke konsol SIEM dan — khusus pada lingkungan lab — memicu blokir sementara.")
    body(doc, "Pada lapisan aplikasi, proyek ini sengaja menerapkan penahanan berbasis identitas: "
              "akun dikunci setelah lima percobaan kata sandi salah, penghitung kegagalan dipisahkan "
              "per identitas dan per perangkat dengan eskalasi waktu tunggu, serta token sesi "
              "diikatkan pada perangkat yang membuatnya. Dengan cara ini, pergantian alamat IP atau "
              "<i>user-agent</i> tidak mengatur ulang hitungan, dan token yang dicuri tidak dapat "
              "dipakai dari perangkat lain. Keputusan ini merupakan penerapan langsung dari gagasan "
              "<i>Pyramid of Pain</i>: blokir IP tetap disediakan, tetapi ditempatkan sebagai tindakan "
              "penahanan sementara, bukan pertahanan utama.")
    body(doc, "Seluruh sistem dijalankan di atas Docker Compose agar dapat direproduksi: storefront, "
              "basis data, Nginx lab, Fluent Bit, Wazuh Manager, Wazuh Indexer, dashboard, konsol "
              "SIEM, dan layanan firewall berada dalam satu berkas orkestrasi. Lingkungan uji dibatasi "
              "pada jaringan laboratorium terisolasi sehingga tindakan respons otomatis tidak "
              "menyentuh jaringan kampus maupun host pengguna. Gambar 1.1 merangkum arsitektur "
              "tersebut, mulai dari permintaan pengguna hingga peringatan yang muncul di SIEM.")

    figure(doc, *FIGURES[0])
    figure(doc, *FIGURES[1])
    figure(doc, *FIGURES[2])
    figure(doc, *FIGURES[3])
    figure(doc, *FIGURES[4])

    body(doc, "Dengan batasan tersebut, proyek ini diposisikan sebagai <i>proof of concept</i> pusat "
              "operasi keamanan berskala kecil: cukup kecil untuk dijalankan pada satu mesin, tetapi "
              "cukup lengkap untuk memperlihatkan siklus penuh — peristiwa terjadi, tercatat, "
              "terdeteksi, dialihkan menjadi peringatan, dan ditindaklanjuti secara terukur.")

    heading(doc, "1.2  Rumusan Masalah", level=2)
    body(doc, "Berdasarkan latar belakang di atas, masalah yang dijawab proyek ini dirumuskan sebagai "
              "berikut.", space_after=6)
    numbered(doc, [
        "Bagaimana merancang aplikasi e-commerce yang menangani autentikasi, kontrol akses berbasis "
        "peran, checkout, dan administrasi toko dalam satu basis kode yang dapat dijalankan ulang?",
        "Bagaimana mengumpulkan peristiwa keamanan aplikasi dan log server ke dalam Wazuh sebagai "
        "SIEM terpusat, sehingga peristiwa dapat dikorelasikan dan ditampilkan pada satu konsol?",
        "Bagaimana merancang kontrol keamanan yang tetap efektif ketika penyerang mengganti alamat IP "
        "atau perangkat, tanpa melumpuhkan pengguna sah pada jaringan yang sama?",
        "Bagaimana menguji bahwa peringatan dan tindakan respons benar-benar bekerja, bukan hanya "
        "terkonfigurasi?",
    ])

    heading(doc, "1.3  Tujuan", level=2)
    body(doc, "Sejalan dengan rumusan masalah, tujuan proyek adalah sebagai berikut.", space_after=6)
    numbered(doc, [
        "Merancang dan mengimplementasikan aplikasi e-commerce dengan autentikasi berlapis, kontrol "
        "akses berbasis peran, checkout, dan ruang administrasi.",
        "Mengintegrasikan log keamanan aplikasi dan log server ke Wazuh, kemudian menyusun decoder "
        "serta rule lokal untuk peristiwa autentikasi dan tindakan administratif.",
        "Menerapkan penahanan berbasis identitas dan perangkat — kunci akun, eskalasi waktu tunggu, "
        "pengikatan sesi — sebagai pengganti ketergantungan pada blokir alamat IP.",
        "Menguji alur deteksi dan respons secara menyeluruh, mulai dari permintaan HTTP, catatan log, "
        "peringatan Wazuh, hingga tindakan firewall pada lingkungan lab.",
    ])

    heading(doc, "1.4  Manfaat", level=2)
    body(doc, "<b>Bagi klien atau institusi.</b> Laboratorium memperoleh contoh sistem toko yang sudah "
              "dilengkapi jalur pemantauan dan aturan deteksi, sehingga dapat dipakai sebagai bahan "
              "praktikum keamanan aplikasi, simulasi insiden, dan demonstrasi alur kerja SOC tanpa "
              "harus membangun sistem dari awal.")
    body(doc, "<b>Bagi mahasiswa atau penulis.</b> Proyek ini menjadi latihan menyatukan beberapa "
              "disiplin sekaligus: pengembangan aplikasi web, pengelolaan sesi dan autentikasi, "
              "konfigurasi container, pengumpulan log, penulisan rule korelasi, serta pengujian "
              "keamanan yang dapat dibuktikan ulang.")
    body(doc, "<b>Bagi pembaca dan pengembang selanjutnya.</b> Laporan dan repositori ini dapat "
              "menjadi referensi tentang cara menempatkan kontrol aplikasi dan SIEM pada satu "
              "kesatuan: bukan sekadar memasang Wazuh, tetapi memastikan peristiwa yang penting "
              "benar-benar tercatat, terdeteksi, dan ditindaklanjuti dengan batas yang jelas.")


def pustaka(doc) -> None:
    heading(doc, "Daftar Pustaka", level=1, page_break=True, space_before=0, space_after=12)
    refs = [
        "Bianco, D. J. (2013). <i>The Pyramid of Pain</i>. Enterprise Detection &amp; Response. "
        "Diakses 6 Desember 2026 dari https://detect-respond.blogspot.com/2013/03/the-pyramid-of-pain.html",
        "Kent, K., &amp; Souppaya, M. (2006). <i>Guide to Computer Security Log Management</i> "
        "(NIST Special Publication 800-92). National Institute of Standards and Technology.",
        "OWASP Foundation. (2021). <i>OWASP Top 10:2021 — The Ten Most Critical Web Application "
        "Security Risks</i>. Diakses dari https://owasp.org/Top10/",
        "Wazuh Inc. (2024). <i>Wazuh Documentation: Architecture, Decoders, and Rules</i>. "
        "Diakses dari https://documentation.wazuh.com/",
        "Hardt, D. (2012). <i>The OAuth 2.0 Authorization Framework</i> (RFC 6749). IETF.",
        "Sakimura, N., Bradley, J., Jones, M., de Medeiros, B., &amp; Mortimore, C. (2015). "
        "<i>OpenID Connect Core 1.0</i>. OpenID Foundation.",
    ]
    numbered(doc, [r.replace("&amp;", "&") for r in refs], size=9.4, left=6, hang=6, space_after=7,
             line=14.5)


def setup_styles(doc) -> None:
    normal = doc.styles["Normal"]
    normal.font.name = "Georgia"
    normal.font.size = Pt(11)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), "Georgia")
    normal.paragraph_format.space_after = Pt(9)
    normal.paragraph_format.line_spacing = Pt(17.6)


def build(page_map: dict, out: Path) -> None:
    doc = Document()
    setup_styles(doc)

    s = doc.sections[0]
    s.page_width = Mm(210)
    s.page_height = Mm(297)
    s.top_margin = Mm(20)
    s.bottom_margin = Mm(18)
    s.left_margin = Mm(19)
    s.right_margin = Mm(19)
    s.footer_distance = Mm(9)
    page_number_format(s, "lowerRoman", 1)
    s.different_first_page_header_footer = True
    footer(s, show_page=True)  # nomor halaman romawi (i–v)
    first = s.first_page_footer
    first.is_linked_to_previous = False
    for para in first.paragraphs:
        for run in para.runs:
            run.text = ""

    cover(doc)
    identity_section(doc)
    pengantar(doc)
    daftar_isi(doc, page_map)
    daftar_gambar(doc, page_map)

    body_section = doc.add_section(WD_SECTION.NEW_PAGE)
    page_number_format(body_section, "decimal", 1)
    footer(body_section, show_page=True)

    bab1(doc, page_map)
    pustaka(doc)

    doc.save(out)
    print("saved:", out, out.stat().st_size // 1024, "KB")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", default=str(ROOT / "toc-word.json"))
    ap.add_argument("--out", default=str(ROOT / "Laporan_PBL_M10_4332511031_Sthyven_Reyza_Sany.docx"))
    args = ap.parse_args()
    page_map = {}
    f = Path(args.map)
    if f.exists():
        page_map = json.loads(f.read_text(encoding="utf8"))
    build(page_map, Path(args.out))


if __name__ == "__main__":
    main()