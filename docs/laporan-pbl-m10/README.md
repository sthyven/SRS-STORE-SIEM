# Laporan PBL Minggu 10

Laporan bagian awal + Bab I Pendahuluan, disusun mengikuti struktur pada
`Minggu 10 RKS SEM 3.pptx` (Politeknik Negeri Batam, Rekayasa Keamanan Siber).

| Berkas | Isi |
|---|---|
| `Laporan_PBL_M10_4332511031_Sthyven_Reyza_Sany.pdf` | **Deliverable siap submit** (13 halaman, bernomor) |
| `laporan.html` | Sumber laporan; gambar sudah di-*inline* sebagai data URI |
| `build.py` | Generator HTML dari teks + gambar |
| `figures/arsitektur.html` | Diagram arsitektur (dirender ke `img/arsitektur.png`) |
| `img/` | Gambar yang dipakai laporan (JPEG hasil kompresi) |
| `toc.json` | Nomor halaman hasil ekstraksi PDF, dipakai *pass 2* |

## Membangun ulang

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

## Catatan

- Nomor halaman di daftar isi dan daftar gambar dihitung dari PDF, bukan diketik manual.
  Setelah mengubah teks, ulangi langkah 3–4.
- Halaman terakhir berisi catatan penyusun (nama pengusul/manajer/klien, anggota tim).
  Hapus halaman itu sebelum submit; daftar pustaka berada di halaman sebelumnya.
- Gambar 1.2–1.5 diambil dari aplikasi yang berjalan di `127.0.0.1:8001` (toko) dan
  `127.0.0.1:8000` (konsol SIEM).