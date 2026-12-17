#!/usr/bin/env python3
"""60-isi-docx.py — isi 11 penanda [isi #1]..[isi #11] di draf laporan JS-05.

Masukan: berkas teks hasil `25-bukti-offline.sh` / `40-isi-laporan.sh`
(/root/js-05-laporan-isi.txt), yang berisi baris bernomor seperti:

     1 IP aktual                  : 10.10.11.10/24 (ens33, gateway 10.10.11.1)
     ...
    11 rule ID                    : 5403 (level 3; Successful sudo to ROOT executed)

Skrip juga menerima baris sederhana `1: nilai` (satu per baris) kalau kamu menyalin
manual. Baris tanpa nomor (judul, keterangan) diabaikan.

Pakai (dari Windows, Git Bash):
    uv run --no-project --python 3.13 --with python-docx python 60-isi-docx.py \
        "C:/Users/User/Downloads/JS-05 Milestone 2 Wazuh - Draf.docx" \
        "C:/Users/User/Downloads/laporan-isi.txt"

Keluaran: berkas baru "<nama> - Terisi.docx" di folder yang sama (draf asli TIDAK
ditimpa). Opsi tambahan:
    --out PATH      tentukan nama berkas keluaran
    --isi 7 "..."   menimpa nilai nomor tertentu (mis. nomor 7 dari 55-check-host-access.sh)
    --dry-run       hanya tampilkan pemetaan, tidak menulis berkas
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

try:
    from docx import Document
    from docx.text.paragraph import Paragraph
except ImportError:  # pragma: no cover
    sys.exit("python-docx belum ada. Jalankan lewat:\n"
             "  uv run --no-project --python 3.13 --with python-docx python 60-isi-docx.py ...")

MARKER = re.compile(r"\[isi\s*#?\s*(\d{1,2})\s*\]")
RANGE_MENTION = re.compile(r"\[isi\s*#?\s*\d+\s*\]\s*[-–—]\s*\[isi\s*#?\s*\d+\s*\]")
NUMBERED = re.compile(r"^\s*(\d{1,2})[\s.:\t]+(\S.*?)\s*$")


def parse_values(path: Path) -> dict[int, str]:
    """Ambil 'nomor -> nilai' dari berkas teks keluaran skrip bukti."""
    values: dict[int, str] = {}
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        m = NUMBERED.match(line)
        if not m:
            continue
        num = int(m.group(1))
        rest = m.group(2)
        if ":" in rest:                      # format skrip: "label : nilai"
            label, _, val = rest.partition(":")
            val = val.strip()
        else:                                # format ringkas: "nilai saja"
            label, val = "", rest.strip()
        if not val or num > 20:
            continue
        values[num] = val
    return values


def iter_paragraphs(doc):
    """Semua paragraf di badan dokumen: isi sel, tabel bersarang, kotak teks."""
    for el in doc.element.body.iter():
        if el.tag.endswith("}p"):
            yield Paragraph(el, doc)


def fill_paragraph(para, values: dict[int, str]) -> int:
    """Ganti penanda di satu paragraf. Mengembalikan jumlah penggantian.

    Penanda bisa terpecah ke beberapa run (Word sering memecah teks), jadi teks
    paragraf dirakit ulang: run pertama menampung hasil akhir, run lain dikosongkan.
    """
    if not para.runs or "[isi" not in para.text:
        return 0
    full = "".join(r.text for r in para.runs)
    if not MARKER.search(full):
        return 0
    if RANGE_MENTION.search(full):
        # Kalimat petunjuk ("Bagian bertanda [isi #1]-[isi #11] ..."), bukan kolom isian.
        return 0

    def repl(m: re.Match[str]) -> str:
        num = int(m.group(1))
        return values.get(num, m.group(0))

    new = MARKER.sub(repl, full)
    if new == full:
        return 0
    para.runs[0].text = new
    for run in para.runs[1:]:
        run.text = ""
    return len(MARKER.findall(full))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("docx", type=Path, help="draf .docx")
    ap.add_argument("data", type=Path, help="berkas teks berisi nilai bernomor")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--isi", nargs=2, action="append", metavar=("NOMOR", "NILAI"),
                    help="timpa nilai nomor tertentu, mis. --isi 7 'HTTP 200 dari host'")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--hapus-catatan", action="store_true",
                    help="hapus paragraf petunjuk 'Bagian bertanda [isi #1]-[isi #11] ...' "
                         "(kalimat status draf yang sudah tidak berlaku setelah diisi)")
    args = ap.parse_args()

    if not args.docx.is_file():
        sys.exit(f"tidak ada berkas: {args.docx}")
    if not args.data.is_file():
        sys.exit(f"tidak ada berkas nilai: {args.data}")

    values = parse_values(args.data)
    for item in args.isi or []:
        values[int(item[0])] = item[1]

    missing = [n for n in range(1, 12) if n not in values or not values[n].strip()]
    doc = Document(str(args.docx))
    total = 0
    notes = []
    for para in iter_paragraphs(doc):
        if RANGE_MENTION.search(para.text):
            notes.append(para)
        total += fill_paragraph(para, values)

    print(f"nilai terbaca dari {args.data.name}: {len(values)}")
    for n in sorted(values):
        print(f"  {n:2d} = {values[n]}")
    if missing:
        print("PERINGATAN: nomor tanpa nilai (penanda dibiarkan):", ", ".join(map(str, missing)))
    print(f"penanda diganti: {total}")

    if notes:
        if args.hapus_catatan:
            for para in notes:
                para._element.getparent().remove(para._element)
            print(f"catatan status draf dihapus: {len(notes)} paragraf")
        else:
            print(f"catatan status draf dibiarkan: {len(notes)} paragraf "
                  "(pakai --hapus-catatan untuk membuangnya)")

    if args.dry_run:
        return 0

    out = args.out or args.docx.with_name(args.docx.stem + " - Terisi" + args.docx.suffix)
    doc.save(str(out))

    leftover = [p.text.strip()[:90] for p in iter_paragraphs(Document(str(out)))
                if "[isi" in p.text and not RANGE_MENTION.search(p.text)]
    print(f"tersimpan: {out}")
    print(f"sisa penanda [isi]: {len(leftover)}")
    for t in leftover:
        print("  -", t)
    return 0 if not leftover else 2


if __name__ == "__main__":
    raise SystemExit(main())
