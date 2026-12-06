"""Bangun laporan PBL Minggu 10 (HTML siap cetak).

Pemakaian:
    python build.py --pass 1     # nomor halaman daftar isi masih placeholder
    python build.py --pass 2     # memakai toc.json hasil ekstraksi PDF
"""
from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent
IMG = ROOT / "img"
SRC = Path("C:/Users/User/AppData/Local/hermes/cache/scratch/rev")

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


def jpeg_b64(path: Path, width: int = 1500, quality: int = 82) -> str:
    with Image.open(path) as image:
        if image.mode in ("RGBA", "LA", "P"):
            image = image.convert("RGBA")
            canvas = Image.new("RGB", image.size, (255, 255, 255))
            canvas.paste(image, mask=image.split()[-1])
            image = canvas
        else:
            image = image.convert("RGB")
        if image.width > width:
            image = image.resize((width, round(image.height * width / image.width)), Image.LANCZOS)
        target = IMG / (path.stem + ".jpg")
        image.save(target, "JPEG", quality=quality, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(target.read_bytes()).decode()


FIGURES = [
    ("1.1", "Arsitektur Umbrella Store dan jalur log keamanan menuju Wazuh", IMG / "arsitektur.png",
     "Diagram dua jalur: aplikasi toko (kiri-atas) dan pemantauan serta respons defensif (bawah). "
     "Peristiwa autentikasi ditulis sebagai JSON lines lalu dievaluasi rule lokal Wazuh."),
    ("1.2", "Halaman beranda Umbrella Store dengan navigasi radial dan komponen 3D", SRC / "shot-home.png",
     "Emblem tiga dimensi dirender dengan three.js di belakang kartu produk; hub radial di kiri merupakan navigasi utama."),
    ("1.3", "Navigasi radial dalam keadaan terbuka", SRC / "shot-radial.png",
     "Item tersusun pada busur; radius dan jarak sudutnya dihitung ulang mengikuti jumlah item."),
    ("1.4", "Panel masuk dan daftar dengan opsi Google", SRC / "final-auth.png",
     "Panel merek beranimasi; tombol Google hanya aktif bila kredensial OAuth tersedia (fail closed)."),
    ("1.5", "Konsol SIEM bertema gelap dengan palet merah-hitam", SRC / "siem-final.png",
     "Konsol lab menampilkan status pipeline; dashboard Wazuh berjalan pada port 8443."),
]

SECTIONS = [
    ("bab1", "BAB I  PENDAHULUAN", 1, "1"),
    ("latar", "1.1  Latar Belakang", 2, "1"),
    ("rumusan", "1.2  Rumusan Masalah", 2, "3"),
    ("tujuan", "1.3  Tujuan", 2, "3"),
    ("manfaat", "1.4  Manfaat", 2, "4"),
    ("pustaka", "Daftar Pustaka", 1, "5"),
]


def figure_block(number, caption, path, note):
    src = jpeg_b64(path)
    return f"""
    <figure>
      <img src="{src}" alt="{caption}">
      <figcaption><strong>Gambar {number}</strong> {caption}<br><span class="fignote">{note}</span></figcaption>
    </figure>"""


def build(page_map: dict[str, str]) -> str:
    figures = "".join(figure_block(*item) for item in FIGURES)

    toc_rows = ""
    for ident, title, level, fallback in SECTIONS:
        page = page_map.get(ident, fallback)
        cls = {0: "toc-top", 1: "toc-bab", 2: "toc-sub"}[level]
        toc_rows += f'<li class="{cls}"><span>{title}</span><i></i><b>{page}</b></li>'

    fig_rows = "".join(
        f'<li><span>Gambar {number}  {caption}</span><i></i><b>{page_map.get("fig" + number, "6")}</b></li>'
        for number, caption, _, _ in FIGURES
    )

    html = f"""<!doctype html>
<html lang="id"><head><meta charset="utf-8">
<title>Laporan PBL Minggu 10 — {IDENT['nama']}</title>
<style>
  @page {{ size: A4; margin: 20mm 19mm 18mm; }}
  * {{ box-sizing: border-box; }}
  html, body {{ margin: 0; padding: 0; }}
  body {{ font: 10.8pt/1.62 "Georgia", "Times New Roman", serif; color: #231a1c; }}
  p {{ margin: 0 0 9pt; text-align: justify; }}
  h1, h2, h3 {{ font-family: "Segoe UI", Arial, sans-serif; color: #7d1122; page-break-after: avoid; }}
  h1 {{ font-size: 16pt; margin: 0 0 12pt; letter-spacing: .01em; }}
  h2 {{ font-size: 12.6pt; margin: 16pt 0 7pt; }}
  .pb {{ page-break-before: always; }}
  .muted {{ color: #6f5c61; }}
  .accent {{ color: #a71930; }}
  .kicker {{ font: 700 8.5pt/1.4 "Segoe UI", Arial, sans-serif; letter-spacing: .22em; color: #a71930; text-transform: uppercase; }}

  /* ---------- cover ---------- */
  .cover {{ height: 245mm; display: flex; flex-direction: column; justify-content: space-between; text-align: center; }}
  .cover .top {{ padding-top: 8mm; }}
  .cover .rule {{ width: 62mm; height: 3px; margin: 6mm auto; background: #a71930; }}
  .mark {{ width: 30mm; height: 30mm; margin: 0 auto 4mm; display: block; }}
  .inst {{ font: 700 12pt/1.5 "Segoe UI", Arial, sans-serif; letter-spacing: .04em; }}
  .inst small {{ display: block; font-size: 9.4pt; font-weight: 500; color: #5d4b50; letter-spacing: .02em; }}
  .cover .mid {{ padding: 0 4mm; }}
  .cover .kind {{ font: 700 11pt/1.5 "Segoe UI", Arial, sans-serif; letter-spacing: .3em; color: #a71930; }}
  .cover h1 {{ font-size: 23pt; line-height: 1.24; margin: 7mm 0 5mm; }}
  .cover .sub {{ font-size: 10.6pt; color: #564349; }}
  .cover .by {{ margin-top: 10mm; font: 10.4pt/1.75 "Segoe UI", Arial, sans-serif; }}
  .cover .by b {{ display: block; font-size: 12pt; }}
  .cover .foot {{ font: 700 10.5pt/1.5 "Segoe UI", Arial, sans-serif; }}

  /* ---------- tables ---------- */
  table {{ width: 100%; border-collapse: collapse; font: 9.7pt/1.5 "Segoe UI", Arial, sans-serif; margin: 0 0 10pt; }}
  th, td {{ border: 1px solid #d9c7cb; padding: 5pt 7pt; vertical-align: top; text-align: left; }}
  th {{ background: #f7ecee; color: #6c1020; font-weight: 700; }}
  td.k {{ width: 34%; background: #fcf7f8; font-weight: 600; }}
  caption {{ caption-side: top; text-align: left; font: 700 9.4pt/1.5 "Segoe UI", Arial, sans-serif; color: #7d1122; padding-bottom: 4pt; }}
  tr, table {{ page-break-inside: avoid; }}

  /* ---------- toc ---------- */
  ul.toc {{ list-style: none; margin: 0; padding: 0; font: 10.3pt/1.9 "Segoe UI", Arial, sans-serif; }}
  ul.toc li {{ display: flex; align-items: baseline; gap: 4px; }}
  ul.toc i {{ flex: 1; border-bottom: 1px dotted #bda9ae; transform: translateY(-3px); }}
  ul.toc b {{ font-weight: 600; min-width: 12mm; text-align: right; }}
  ul.toc .toc-bab {{ font-weight: 700; color: #7d1122; margin-top: 7pt; }}
  ul.toc .toc-sub {{ padding-left: 7mm; font-size: 9.9pt; }}
  h2.sec {{ display: flex; align-items: baseline; gap: 12px; border-bottom: 2px solid #a71930; padding-bottom: 6pt; }}
  h2.sec span.no {{ font-size: 9pt; letter-spacing: .2em; color: #a71930; }}

  /* ---------- figures ---------- */
  figure {{ margin: 10pt 0 14pt; page-break-inside: avoid; text-align: center; }}
  figure img {{ width: 100%; border: 1px solid #e0d2d5; border-radius: 4px; }}
  figcaption {{ margin-top: 5pt; font: 9.2pt/1.5 "Segoe UI", Arial, sans-serif; color: #463238; text-align: left; }}
  .fignote {{ color: #7a666b; font-size: 8.7pt; }}

  /* ---------- body ---------- */
  .lead {{ font-size: 11.2pt; }}
  blockquote {{ margin: 10pt 0; padding: 9pt 12pt; border-left: 3px solid #a71930; background: #fdf5f6;
               font: 9.8pt/1.6 "Segoe UI", Arial, sans-serif; color: #4a353b; }}
  ol, ul {{ margin: 0 0 9pt 16pt; padding: 0; }}
  li {{ margin-bottom: 4pt; }}
  .refs {{ font-size: 9.4pt; line-height: 1.55; }}
  .refs li {{ margin-bottom: 7pt; text-align: left; }}
  .note-box {{ margin-top: 12pt; border: 1px dashed #c9a94e; background: #fffaf0; padding: 12pt 14pt;
               font: 9.4pt/1.6 "Segoe UI", Arial, sans-serif; color: #584416; }}
  .note-box h3 {{ margin: 0 0 6pt; font-size: 10pt; color: #8a6a12; }}
  .note-box li {{ margin-bottom: 3pt; }}
  .sign {{ margin-top: 16pt; text-align: right; font: 10.2pt/1.7 "Segoe UI", Arial, sans-serif; }}
  .center {{ text-align: center; }}
</style></head>
<body>

<!-- ================= COVER ================= -->
<section class="cover">
  <div class="top">
    <img class="mark" src="{jpeg_b64(IMG / 'umbrella-mark.png', 700, 92)}" alt="Lambang Umbrella Store">
    <div class="inst">{IDENT['kampus']}
      <small>Jurusan {IDENT['jurusan']} — Program Studi {IDENT['prodi']}</small>
    </div>
    <div class="rule"></div>
  </div>
  <div class="mid">
    <div class="kind">LAPORAN AKHIR</div>
    <div class="kind" style="letter-spacing:.18em;color:#7d1122">PROJECT BASED LEARNING</div>
    <h1>{JUDUL}</h1>
    <div class="sub">{SUBJUDUL}</div>
    <div class="by">
      Disusun oleh
      <b>{IDENT['nama']}</b>
      NIM {IDENT['nim']} · {IDENT['kelas']}
    </div>
  </div>
  <div class="foot">
    {IDENT['kampus']}<br>{IDENT['tahun']}
  </div>
</section>

<!-- ================= IDENTITAS ================= -->
<section class="pb" id="identitas">
  <h1>Identitas Proyek</h1>
  <table>
    <caption>Tabel 1  Identitas proyek PBL</caption>
    <tr><td class="k">Judul Proyek</td><td>{JUDUL}</td></tr>
    <tr><td class="k">Pengusul Proyek</td><td>Luki Aswar, M.Pd. — Program Studi Rekayasa Keamanan Siber</td></tr>
    <tr><td class="k">Manajer Proyek</td><td>Luki Aswar, M.Pd.</td></tr>
    <tr><td class="k">Co-Manajer</td><td>—</td></tr>
    <tr><td class="k">Klien</td><td>Laboratorium Rekayasa Keamanan Siber, Politeknik Negeri Batam</td></tr>
    <tr><td class="k">Luaran</td><td>Laporan Akhir, Video Presentasi dan Demo, Poster, Manual Book</td></tr>
    <tr><td class="k">Repository</td><td>github.com/sthyven/SRS-STORE-SIEM</td></tr>
    <tr><td class="k">Lingkungan uji</td><td>Docker Compose — storefront <span class="accent">:8001</span>, konsol SIEM <span class="accent">:8000</span>, dashboard Wazuh <span class="accent">:8443</span></td></tr>
  </table>

  <table>
    <caption>Tabel 2  Tim PBL dan pembagian tugas</caption>
    <tr><th>No</th><th>Nama</th><th>NIM</th><th>Prodi</th><th>Pembagian tugas</th></tr>
    <tr>
      <td>1</td><td>{IDENT['nama']}</td><td>{IDENT['nim']}</td><td>{IDENT['prodi']}</td>
      <td>Merancang arsitektur aplikasi dan pipeline log, mengimplementasikan storefront, autentikasi,
          kontrol akses berbasis peran, checkout, serta rule deteksi Wazuh; menyusun dokumentasi dan laporan.</td>
    </tr>
  </table>

  <blockquote>
    Proyek dikerjakan pada satu repositori yang sama antara aplikasi toko dan konsol pemantauan.
    Keduanya berjalan sebagai layanan terpisah dengan basis data, port, dan sesi yang tidak saling bercampur.
  </blockquote>
</section>

<!-- ================= KATA PENGANTAR ================= -->
<section class="pb" id="pengantar">
  <h1>Kata Pengantar</h1>
  <p>Puji syukur penulis panjatkan kepada Tuhan Yang Maha Esa karena atas rahmat-Nya laporan akhir
  Project Based Learning (PBL) dengan judul <em>“{JUDUL}”</em> dapat disusun hingga tahap bagian awal
  dan Bab I Pendahuluan.</p>
  <p>Laporan ini disusun sebagai bagian dari pelaksanaan PBL dan salah satu persyaratan penilaian
  akhir semester pada Program Studi Rekayasa Keamanan Siber, Jurusan Teknik Informatika,
  Politeknik Negeri Batam. Isi laporan menjelaskan konteks permasalahan, alasan pemilihan solusi,
  serta capaian yang ingin diraih proyek.</p>
  <p>Pada kesempatan ini penulis menyampaikan terima kasih kepada dosen pengampu dan manajer proyek
  atas arahan mengenai sistematika laporan dan ruang lingkup pekerjaan; kepada pihak laboratorium
  yang menyediakan lingkungan uji terisolasi; serta kepada rekan satu tim atas kerja sama selama
  perancangan dan pengujian sistem.</p>
  <p>Penulis menyadari laporan ini masih memiliki keterbatasan, terutama karena beberapa bagian
  (metodologi, hasil pengujian rinci, dan pembahasan) belum disusun pada tahap ini. Karena itu,
  kritik dan saran yang membangun sangat diharapkan demi penyempurnaan laporan berikutnya.</p>
  <p>Akhirnya, penulis berharap laporan ini bermanfaat bagi pembaca yang ingin memahami penerapan
  pusat operasi keamanan (SOC) sederhana pada aplikasi e-commerce, serta bagi pengembangan proyek
  serupa di lingkungan laboratorium maupun produksi terbatas.</p>
  <div class="sign">
    Batam, Desember {IDENT['tahun']}<br><br><br>
    <strong>{IDENT['nama']}</strong>
  </div>
</section>

<!-- ================= DAFTAR ISI ================= -->
<section class="pb" id="daftar-isi">
  <h2 class="sec"><span class="no">DAFTAR ISI</span></h2>
  <ul class="toc">
    <li class="toc-top"><span>Halaman Judul</span><i></i><b>i</b></li>
    <li class="toc-top"><span>Identitas Proyek</span><i></i><b>{page_map.get('identitas', 'ii')}</b></li>
    <li class="toc-top"><span>Kata Pengantar</span><i></i><b>{page_map.get('pengantar', 'iii')}</b></li>
    <li class="toc-top"><span>Daftar Isi</span><i></i><b>iv</b></li>
    <li class="toc-top"><span>Daftar Gambar</span><i></i><b>{page_map.get('daftar-gambar', 'v')}</b></li>
    {toc_rows}
  </ul>
</section>

<!-- ================= DAFTAR GAMBAR ================= -->
<section class="pb" id="daftar-gambar">
  <h2 class="sec"><span class="no">DAFTAR GAMBAR</span></h2>
  <ul class="toc">{fig_rows}</ul>
</section>

<!-- ================= BAB I ================= -->
<section class="pb" id="bab1">
  <h1 style="font-family:'Segoe UI',Arial,sans-serif;font-size:15pt;letter-spacing:.02em">BAB I<br>PENDAHULUAN</h1>

  <h2 id="latar">1.1  Latar Belakang</h2>
  <p>Perdagangan elektronik telah menjadi kanal utama bagi usaha kecil dan laboratorium pendidikan untuk
  menjual produk, menerima pesanan, dan mengelola pembayaran. Bersamaan dengan itu, permukaan serangan
  ikut melebar: formulir masuk, unggahan berkas, sesi pengguna, dan panel administrasi menjadi titik yang
  paling sering diuji penyerang. Kategori risiko pada <em>OWASP Top 10</em> — terutama <em>Broken Access
  Control</em>, <em>Identification and Authentication Failures</em>, dan <em>Security Misconfiguration</em>
  — menunjukkan bahwa kelemahan yang paling sering terjadi justru berada pada lapisan aplikasi, bukan pada
  infrastruktur jaringan semata (OWASP Foundation, 2021).</p>

  <p>Masalah berikutnya muncul setelah serangan terjadi: banyak organisasi kecil tidak memiliki catatan
  peristiwa yang cukup untuk menjawab pertanyaan sederhana seperti “siapa yang mencoba masuk ke akun ini,
  dari mana, dan kapan?”. Bila log tersebar di beberapa berkas dan tidak terpusat, investigasi menjadi
  lambat. NIST SP 800-92 menegaskan bahwa tata kelola log perlu mencakup penetapan sumber, penyimpanan
  terpusat, serta peninjauan berkala agar peristiwa keamanan dapat direkonstruksi (Kent &amp; Souppaya,
  2006). Di sisi lain, <em>Security Information and Event Management</em> (SIEM) menyatukan pengumpulan,
  normalisasi, korelasi, dan peringatan sehingga peristiwa dari berbagai sumber dapat dinilai dalam satu
  tempat (Wazuh Inc., 2024).</p>

  <p>Namun, pemantauan saja tidak cukup bila respons yang dipilih berada pada indikator yang mudah
  diubah penyerang. Konsep <em>Pyramid of Pain</em> menempatkan <em>hash</em>, alamat IP, dan nama domain
  pada lapisan bawah karena dapat diganti dalam hitungan detik hingga jam, sedangkan <em>Tools, Techniques,
  and Procedures</em> (TTP) berada di puncak karena paling mahal untuk diubah (Bianco, 2013). Praktik yang
  umum terjadi di laboratorium adalah memblokir alamat IP lalu menganggap masalah selesai; padahal
  penyerang dapat kembali dari alamat lain, sementara pengguna sah pada jaringan yang sama berisiko ikut
  terdampak.</p>

  <p>Berangkat dari tiga persoalan tersebut — permukaan serangan aplikasi yang lebar, log yang tidak
  terpusat, dan respons yang bertumpu pada indikator murah — proyek ini membangun dua komponen yang
  saling melengkapi. Komponen pertama adalah <strong>Umbrella Store</strong>, aplikasi toko berbasis
  FastAPI yang menangani pendaftaran dan masuk (kata sandi, kode verifikasi email, serta Google OpenID
  Connect), pengelolaan peran pembeli/penjual/kurir/admin, katalog, keranjang, checkout, pelacakan
  pesanan, ulasan, dan laporan penjualan. Komponen kedua adalah <strong>pusat pemantauan berbasis
  Wazuh</strong> yang mengumpulkan log aplikasi dan log server, mengevaluasinya dengan rule lokal, lalu
  menyalurkannya ke konsol SIEM dan — khusus pada lingkungan lab — memicu blokir sementara.</p>

  <p>Pada lapisan aplikasi, proyek ini sengaja menerapkan penahanan berbasis identitas: akun dikunci
  setelah lima percobaan kata sandi salah, penghitung kegagalan dipisahkan per identitas dan per
  perangkat dengan eskalasi waktu tunggu, serta token sesi diikatkan pada perangkat yang membuatnya.
  Dengan cara ini, pergantian alamat IP atau <em>user-agent</em> tidak mengatur ulang hitungan, dan token
  yang dicuri tidak dapat dipakai dari perangkat lain. Keputusan ini merupakan penerapan langsung dari
  gagasan <em>Pyramid of Pain</em>: blokir IP tetap disediakan, tetapi ditempatkan sebagai tindakan
  penahanan sementara, bukan pertahanan utama.</p>

  <p>Seluruh sistem dijalankan di atas Docker Compose agar dapat direproduksi: storefront, basis data,
  Nginx lab, Fluent Bit, Wazuh Manager, Wazuh Indexer, dashboard, konsol SIEM, dan layanan firewall
  berada dalam satu berkas orkestrasi. Lingkungan uji dibatasi pada jaringan laboratorium terisolasi
  sehingga tindakan respons otomatis tidak menyentuh jaringan kampus maupun host pengguna. Gambar 1.1
  merangkum arsitektur tersebut, mulai dari permintaan pengguna hingga peringatan yang muncul di SIEM.</p>

  {figures}

  <p>Dengan batasan tersebut, proyek ini diposisikan sebagai <em>proof of concept</em> pusat operasi
  keamanan berskala kecil: cukup kecil untuk dijalankan pada satu mesin, tetapi cukup lengkap untuk
  memperlihatkan siklus penuh — peristiwa terjadi, tercatat, terdeteksi, dialihkan menjadi peringatan,
  dan ditindaklanjuti secara terukur.</p>

  <h2 id="rumusan">1.2  Rumusan Masalah</h2>
  <p>Berdasarkan latar belakang di atas, masalah yang dijawab proyek ini dirumuskan sebagai berikut.</p>
  <ol>
    <li>Bagaimana merancang aplikasi e-commerce yang menangani autentikasi, kontrol akses berbasis peran,
        checkout, dan administrasi toko dalam satu basis kode yang dapat dijalankan ulang?</li>
    <li>Bagaimana mengumpulkan peristiwa keamanan aplikasi dan log server ke dalam Wazuh sebagai SIEM
        terpusat, sehingga peristiwa dapat dikorelasikan dan ditampilkan pada satu konsol?</li>
    <li>Bagaimana merancang kontrol keamanan yang tetap efektif ketika penyerang mengganti alamat IP atau
        perangkat, tanpa melumpuhkan pengguna sah pada jaringan yang sama?</li>
    <li>Bagaimana menguji bahwa peringatan dan tindakan respons benar-benar bekerja, bukan hanya
        terkonfigurasi?</li>
  </ol>

  <h2 id="tujuan">1.3  Tujuan</h2>
  <p>Sejalan dengan rumusan masalah, tujuan proyek adalah sebagai berikut.</p>
  <ol>
    <li>Merancang dan mengimplementasikan aplikasi e-commerce dengan autentikasi berlapis, kontrol akses
        berbasis peran, checkout, dan ruang administrasi.</li>
    <li>Mengintegrasikan log keamanan aplikasi dan log server ke Wazuh, kemudian menyusun decoder serta
        rule lokal untuk peristiwa autentikasi dan tindakan administratif.</li>
    <li>Menerapkan penahanan berbasis identitas dan perangkat — kunci akun, eskalasi waktu tunggu,
        pengikatan sesi — sebagai pengganti ketergantungan pada blokir alamat IP.</li>
    <li>Menguji alur deteksi dan respons secara menyeluruh, mulai dari permintaan HTTP, catatan log,
        peringatan Wazuh, hingga tindakan firewall pada lingkungan lab.</li>
  </ol>

  <h2 id="manfaat">1.4  Manfaat</h2>
  <p><strong>Bagi klien atau institusi.</strong> Laboratorium memperoleh contoh sistem toko yang sudah
  dilengkapi jalur pemantauan dan aturan deteksi, sehingga dapat dipakai sebagai bahan praktikum
  keamanan aplikasi, simulasi insiden, dan demonstrasi alur kerja SOC tanpa harus membangun sistem dari awal.</p>
  <p><strong>Bagi mahasiswa atau penulis.</strong> Proyek ini menjadi latihan menyatukan beberapa disiplin
  sekaligus: pengembangan aplikasi web, pengelolaan sesi dan autentikasi, konfigurasi container,
  pengumpulan log, penulisan rule korelasi, serta pengujian keamanan yang dapat dibuktikan ulang.</p>
  <p><strong>Bagi pembaca dan pengembang selanjutnya.</strong> Laporan dan repositori ini dapat menjadi
  referensi tentang cara menempatkan kontrol aplikasi dan SIEM pada satu kesatuan: bukan sekadar
  memasang Wazuh, tetapi memastikan peristiwa yang penting benar-benar tercatat, terdeteksi, dan
  ditindaklanjuti dengan batas yang jelas.</p>
</section>

<!-- ================= DAFTAR PUSTAKA ================= -->
<section class="pb" id="pustaka">
  <h1>Daftar Pustaka</h1>
  <ol class="refs">
    <li>Bianco, D. J. (2013). <em>The Pyramid of Pain</em>. Enterprise Detection &amp; Response.
        Diakses 6 Desember 2026 dari https://detect-respond.blogspot.com/2013/03/the-pyramid-of-pain.html</li>
    <li>Kent, K., &amp; Souppaya, M. (2006). <em>Guide to Computer Security Log Management</em>
        (NIST Special Publication 800-92). National Institute of Standards and Technology.</li>
    <li>OWASP Foundation. (2021). <em>OWASP Top 10:2021 — The Ten Most Critical Web Application
        Security Risks</em>. Diakses dari https://owasp.org/Top10/</li>
    <li>Wazuh Inc. (2024). <em>Wazuh Documentation: Architecture, Decoders, and Rules</em>.
        Diakses dari https://documentation.wazuh.com/</li>
    <li>Hardt, D. (2012). <em>The OAuth 2.0 Authorization Framework</em> (RFC 6749). IETF.</li>
    <li>Sakimura, N., Bradley, J., Jones, M., de Medeiros, B., &amp; Mortimore, C. (2015).
        <em>OpenID Connect Core 1.0</em>. OpenID Foundation.</li>
  </ol>

</section>

<section class="pb" id="catatan">
  <div class="note-box" style="margin-top:0">
    <h3>Catatan untuk penyusun — hapus halaman ini sebelum submit</h3>
    <ul>
      <li>Isi nama <strong>pengusul</strong>, <strong>manajer proyek</strong>, dan <strong>klien</strong> bila berbeda;
          saat ini memakai data dari slide struktur laporan dan laboratorium prodi.</li>
      <li>Bila tim beranggotakan lebih dari satu orang, tambahkan baris pada Tabel 2 beserta pembagian tugasnya.</li>
      <li>Nomor halaman daftar isi dan daftar gambar dihasilkan otomatis dari PDF; periksa ulang setelah
          ada perubahan teks.</li>
      <li>Gambar 1.2–1.5 adalah tangkapan layar aplikasi yang dijalankan pada
          <span class="accent">127.0.0.1:8001</span> dan <span class="accent">127.0.0.1:8000</span>.</li>
    </ul>
  </div>
</section>

</body></html>"""
    return html


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pass", dest="phase", type=int, default=1)
    args = parser.parse_args()

    IMG.mkdir(parents=True, exist_ok=True)
    repo = ROOT.parent.parent
    (IMG / "umbrella-mark.png").write_bytes((repo / "store" / "static" / "umbrella-mark.png").read_bytes())

    page_map = {}
    toc_file = ROOT / "toc.json"
    if args.phase == 2 and toc_file.exists():
        page_map = json.loads(toc_file.read_text(encoding="utf8"))

    output = ROOT / "laporan.html"
    output.write_text(build(page_map), encoding="utf8")
    print(f"pass {args.phase}: {output} ({output.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()