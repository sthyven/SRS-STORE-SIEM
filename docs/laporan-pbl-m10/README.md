# Laporan PBL Minggu 10

Laporan bagian awal + Bab I Pendahuluan, disusun mengikuti struktur pada
`Minggu 10 RKS SEM 3.pptx` (Politeknik Negeri Batam, Rekayasa Keamanan Siber).

| Berkas | Isi |
|---|---|
| `Laporan_PBL_M10_4332511031_Sthyven_Reyza_Sany.docx` | **Word, siap submit** — 11 halaman, tanpa halaman catatan, nomor halaman romawi/arab, daftar isi & daftar gambar cocok dengan halaman Word-nya |
| `Laporan_PBL_M10_4332511031_Sthyven_Reyza_Sany.pdf` | PDF cetak dari `laporan.html` lewat Chrome (13 halaman); halaman terakhir masih berisi catatan penyusun |
| `Laporan_PBL_M10_4332511031_Sthyven_Reyza_Sany_versi-word.pdf` | Ekspor Word dari `.docx`, dipakai memeriksa tata letak dan nomor halaman |
| `laporan.html` | Sumber laporan; gambar sudah di-*inline* sebagai data URI |
| `build.py` | Generator HTML dari teks + gambar |
| `build_docx.py` | Generator `.docx` (python-docx) dari teks yang sama |
| `figures/arsitektur.html` | Diagram arsitektur (dirender ke `img/arsitektur.png`) |
| `img/` | Gambar yang dipakai laporan (JPEG hasil kompresi) |
| `toc.json` | Nomor halaman hasil ekstraksi PDF, dipakai *pass 2* HTML |
| `toc-word.json` | Nomor halaman hasil render Word, dipakai *pass 2* DOCX |

## Membangun ulang HTML → PDF

```powershell
# 1. HTML (pass 1 bila nomor halaman berubah)
uv run --no-project --python 3.13 --with pillow python build.py --pass 1

# 2. cetak PDF lewat Chrome (browser_exec):
#    Page.printToPDF(printBackground=True, preferCSSPageSize=True,
#                    marginTop/Bottom/Left/Right = 0) -> pass1.pdf

# 3. hitung nomor halaman daftar isi & daftar gambar -> toc.json

# 4. HTML pass 2, cetak ulang -> pass2.pdf, lalu beri nomor halaman
#    (romawi untuk bagian awal, arabika mulai BAB I) memakai PyMuPDF
```

## Membangun ulang DOCX

```powershell
# 1. pass 1 (nomor daftar isi masih perkiraan)
uv run --no-project --python 3.13 --with python-docx python build_docx.py --out pass1.docx

# 2. ekspor ke PDF lewat Word (pywin32, ExportAsFixedFormat; Word harus terpasang)
#    lalu pindai halaman tiap judul -> toc-word.json

# 3. pass 2 dengan nomor halaman hasil render
uv run --no-project --python 3.13 --with python-docx python build_docx.py --map toc-word.json
```

## Catatan

- Nomor halaman di daftar isi dan daftar gambar dihitung dari berkas hasil render,
  bukan diketik manual. Setelah mengubah teks, ulangi langkah render + pindai.
- Nomor halaman `.docx` dan `.pdf` berbeda (metrik font Word tidak identik dengan Chrome),
  tetapi daftar isi pada masing-masing berkas cocok dengan halamannya sendiri.
- Versi PDF masih memuat halaman terakhir berisi catatan penyusun; versi `.docx` tidak
  memuatnya, jadi `.docx` yang dipakai untuk submit.
- Gambar 1.2–1.5 diambil dari aplikasi yang berjalan di `127.0.0.1:8001` (toko) dan
  `127.0.0.1:8000` (konsol SIEM).