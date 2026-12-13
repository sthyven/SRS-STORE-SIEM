# Laporan Pengujian — UMBRELLA STORE + SIEM Wazuh

- Waktu: 13 December 2026, 17:10 (lokal)
- Commit: `324c42d`
- Lingkungan: Windows, Docker Compose (`srs-siem`), toko http://127.0.0.1:8001, SIEM http://127.0.0.1:8000
- Hasil: **30 PASS · 0 FAIL · 0 SKIP**

| Bagian | Cakupan |
|---|---|
| A | Tes otomatis: API/unit backend + UI browser |
| B | Infrastruktur: 9 layanan, health endpoint, daemon Wazuh |
| C | Pengerasan HTTP: header, cache, metode bayar |
| D | Autentikasi: OTP email, daftar, masuk, sesi terikat perangkat |
| E | Throttle identitas: 429 + Retry-After |
| F | SIEM: rule terpasang, log terbaca, alert 100300/100301/100311 |
| G | Perlindungan data: avatar privat, ACL admin, metode bayar |

## Hasil per pemeriksaan

| # | Pemeriksaan | Status | Bukti ringkas |
|---|---|---|---|
| 1 | A · API/unit test backend (52 tes) | **PASS** | store, OTP/SMTP, SIEM, sosial, Google, firewall |
| 2 | A · UI pembeli (12 tes) | **PASS** | gagal 0 |
| 3 | A · UI admin/ruang kerja (2 tes) | **PASS** | gagal 0 |
| 4 | B · Semua layanan berjalan | **PASS** | 10 layanan, hilang: tidak ada |
| 5 | B · Kesehatan toko | **PASS** | HTTP 200 · demo_payments=False |
| 6 | B · Kesehatan SIEM API | **PASS** | HTTP 200 |
| 7 | B · Wazuh manager | **PASS** | 9 daemon aktif (clusterd/maild/authd memang nonaktif di lab satu node) |
| 8 | C · Header keamanan halaman | **PASS** | X-Content-Type-Options=ok, X-Frame-Options=ok, Referrer-Policy=ok |
| 9 | C · API tidak di-cache | **PASS** | Cache-Control: no-store |
| 10 | C · Metode bayar sesuai mode demo | **PASS** | aktif: ['cod'] |
| 11 | D · Minta kode verifikasi | **PASS** | HTTP 200 |
| 12 | D · Kode tidak bocor di respons API | **PASS** | respons hanya berisi pesan |
| 13 | D · Email benar-benar sampai (Mailpit) | **PASS** | kode diterima untuk uji.pbl.1797156731@example.test |
| 14 | D · Kode salah ditolak | **PASS** | HTTP 422 |
| 15 | D · Daftar dengan kode benar | **PASS** | HTTP 201 |
| 16 | D · Masuk berhasil | **PASS** | HTTP 200 |
| 17 | D · Profil sesi aktif | **PASS** | HTTP 200 · role=customer |
| 18 | D · Sesi terikat perangkat | **PASS** | token dipakai dari perangkat lain → HTTP 401 |
| 19 | E · Percobaan berulang dikunci (429) | **PASS** | urutan status: [401, 401, 401, 401, 401, 401, 401, 429] · Retry-After=900s |
| 20 | E · Ganti perangkat tidak mereset kunci | **PASS** | percobaan dari UA lain → HTTP 429 |
| 21 | F · Rule toko terpasang | **PASS** | 14 rule: 100300, 100301, 100302, 100303, 100304, 100305, 100306, 100307, 100308, 100309, 100310, 100311, 10031 |
| 22 | F · Log toko dibaca Wazuh | **PASS** | localfile store-security.log: 1 |
| 23 | F · Gagal masuk → alert 100300 | **PASS** | level 3 · Umbrella Store: gagal masuk untuk uji_th · user=uji_throttle_1797156731 ip=172.20.0.1 |
| 24 | F · 6 gagal/5 menit → alert 100301 | **PASS** | level 10 · Umbrella Store: percobaan masuk berulang · user=uji_throttle_1797156731 ip=172.20.0.1 |
| 25 | F · Identitas dikunci → alert 100311 | **PASS** | level 7 · Umbrella Store: percobaan masuk dibatasi · user=uji_throttle_1797156731 ip=172.20.0.1 |
| 26 | F · Sesi dipakai perangkat lain → alert 100312 | **PASS** | level 10 |
| 27 | F · Auto-block hanya untuk 403 Nginx | **INFO** | grup lab_auto_block terpisah dari rule toko (1003xx) — desain anti false-positive |
| 28 | G · Avatar privat (hanya pemilik) | **PASS** | pemilik → HTTP 404 (404 = belum unggah) |
| 29 | G · Riwayat pesanan terbatas pada pemilik | **PASS** | HTTP 200 · 0 pesanan milik sendiri |
| 30 | G · Kontrol akses admin | **PASS** | akun pembeli → HTTP 403 |
| 31 | G · Metode bayar non-aktif ditolak | **PASS** | card saat demo mati → HTTP 422 |

Semua pemeriksaan wajib lulus. Item SKIP berarti fitur opsional belum dikonfigurasi (mis. Google OAuth), bukan kegagalan.

## Lampiran bukti

### python-tests

```
{"event": "firewall_auto_block_expired", "source": "172.29.0.40/32", "expired_at": 100}
C:\Users\User\Documents\web_app\.venv\Lib\site-packages\jose\jwt.py:311: DeprecationWarning: datetime.datetime.utcnow() is deprecated and scheduled for removal in a future version. Use timezone-aware objects to represent datetimes in UTC: datetime.datetime.now(datetime.UTC).
  now = timegm(datetime.utcnow().utctimetuple())
...................................C:\Users\User\Documents\web_app\.venv\Lib\site-packages\httpx\_client.py:822: DeprecationWarning: Setting per-request cookies=<...> is being deprecated, because the expected behaviour on cookie persistence is ambiguous. Set cookies directly on the client instance instead.
  warnings.warn(message, DeprecationWarning)
......C:\Users\User\Documents\web_app\.venv\Lib\site-packages\anyio\streams\memory.py:360: ResourceWarning: Unclosed <MemoryObjectSendStream at 2349049e630>
  warnings.warn(
ResourceWarning: Enable tracemalloc to get the object allocation traceback
C:\Users\User\Documents\web_app\.venv\Lib\site-packages\anyio\streams\memory.py:207: ResourceWarning: Unclosed <MemoryObjectReceiveStream at 2349049e690>
  warnings.warn(
ResourceWarning: Enable tracemalloc to get the object allocation traceback
C:\Users\User\Documents\web_app\.venv\Lib\site-packages\anyio\streams\memory.py:360: ResourceWarning: Unclosed <MemoryObjectSendStream at 2349049e4b0>
  warnings.warn(
ResourceWarning: Enable tracemalloc to get the object allocation traceback
C:\Users\User\Documents\web_app\.venv\Lib\site-packages\anyio\streams\memory.py:207: ResourceWarning: Unclosed <MemoryObjectReceiveStream at 2349049e5d0>
  warnings.warn(
ResourceWarning: Enable tracemalloc to get the object allocation traceback
...........
----------------------------------------------------------------------
Ran 52 tests in 22.066s

OK
```

### store/test_buyer_ui.mjs

```
✔ clicking Keluar revokes the session with the refresh bearer and clears it locally (2921.5981ms)
✔ profile has no duplicate orders action and a refresh cannot resurrect logout (3160.4915ms)
✔ live checkout only offers COD and customer orders have no proof upload (3172.3976ms)
✔ demo checkout submits once, keeps errors inline, and supports payment from orders (3456.3132ms)
✔ login sends one request and preserves errors in the open form (2976.829ms)
✔ auth modal offers Google, explains missing email delivery and animates the brand panel (2913.0536ms)
✔ radial navigation fans out and reaches cart, catalogue and account (3105.2072ms)
✔ profile accepts a photo and restores initials after removal (2827.3373ms)
✔ hero rotates and picks up new products independently of catalogue search (2793.8856ms)
✔ courier can reach the work queue from mobile navigation (2881.2868ms)
✔ empty cart offers a route to the catalogue and Escape restores focus (3094.5154ms)
✔ boot splash clears itself and Escape closes the radial menu (2890.8623ms)
ℹ tests 12
ℹ suites 0
ℹ pass 12
ℹ fail 0
ℹ cancelled 0
ℹ skipped 0
ℹ todo 0
ℹ duration_ms 36523.4962
```

### store/test_admin_ui.mjs

```
✔ admin workspace at 1280px (3226.5548ms)
✔ admin workspace at 500px (3682.9098ms)
ℹ tests 2
ℹ suites 0
ℹ pass 2
ℹ fail 0
ℹ cancelled 0
ℹ skipped 0
ℹ todo 0
ℹ duration_ms 7247.815
```

### mailpit

```
{
 "to": "uji.pbl.1797156731@example.test",
 "subject": "Kode verifikasi UMBRELLA STORE",
 "body": "Kode verifikasi Anda: 492574. Berlaku 10 menit. Jangan bagikan kode ini.\r\n"
}
```

