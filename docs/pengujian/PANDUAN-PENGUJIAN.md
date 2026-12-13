# Panduan Pengujian PBL — UMBRELLA STORE + SIEM

Dokumen ini menjawab dua hal: **apa saja yang diuji** dan **bagaimana membuktikannya**
sebelum demo/sidang. Semua perintah dijalankan dari akar repo `web_app`.

---

## Ringkasan: 7 lapisan pengujian

| Lapis | Yang diuji | Alat | Bukti |
|---|---|---|---|
| **T0** | Statis: sintaks, tipe, impor | `python -m compileall` / impor | log |
| **T1** | Unit/API backend — 52 tes | `python -m unittest store.test_* firewall.test_firewall_api` | `Ran 52 tests … OK` |
| **T2** | UI browser — 14 tes (12 pembeli + 2 admin) | `node --test store/test_buyer_ui.mjs` | `pass 12 / fail 0` |
| **T3** | Infrastruktur: 9 container, health, daemon Wazuh | `docker compose ps`, `/api/health` | tabel status |
| **T4** | Pengerasan HTTP & data | curl + skrip verifikasi | header, 403/401 |
| **T5** | Alur bisnis end-to-end: OTP → daftar → masuk → checkout | skrip verifikasi + Mailpit | kode OTP di Mailpit |
| **T6** | SIEM: deteksi nyata 100300/100301/100311/100312 | skrip verifikasi + `alerts.json` | potongan alert |

Semua lapis dijalankan otomatis oleh satu skrip:

```powershell
cd C:\Users\User\Documents\web_app
.venv\Scripts\python.exe tools\verify_pbl.py            # lengkap (± 4 menit)
.venv\Scripts\python.exe tools\verify_pbl.py --quick    # tanpa tes UI (± 2 menit)
.venv\Scripts\python.exe tools\verify_pbl.py --no-siem   # tanpa Wazuh
```

Hasil: `docs/pengujian/LAPORAN-PENGUJIAN.md` + `hasil.json` (siap dilampirkan).

---

## Yang diperiksa, dan kenapa penting

### A. Tes otomatis kode (52 + 14)

| Berkas | Fokus |
|---|---|
| `store/test_store.py` (18) | katalog, keranjang, checkout, pesanan, admin, header keamanan, throttle, avatar |
| `store/test_otp.py` (15) | SMTP/TLS: relay plaintext hanya untuk host privat, penolakan host publik, digest kode |
| `store/test_siem.py` (2) | format log JSON + field `srcip` yang dibaca Wazuh |
| `store/test_social.py` (6) | Google OAuth: state, PKCE, penukaran kode |
| `store/test_google_auth.py` (7) | sesi Google, penolakan token salah |
| `firewall/test_firewall_api.py` (4) | API blokir: allowlist, kedaluwarsa, hanya 403 |
| `store/test_buyer_ui.mjs` (12) | radial nav, hero carousel, profil+foto, keranjang kosong, splash, Escape |
| `store/test_admin_ui.mjs` (2) | ruang kerja admin pada 1280px dan 500px |

Kalau ada yang merah, jalankan satu berkas untuk jejak lengkap:

```powershell
.venv\Scripts\python.exe -m unittest store.test_store -v
node --test store/test_buyer_ui.mjs
```

### B. Infrastruktur (9 layanan)

```
storefront · nginx · siem-api · wazuh.manager · wazuh.indexer
wazuh.dashboard · mysql · fluent-bit · firewall
```

Yang dicek: semua `running`, `GET /api/health` toko = `{"status":"ok"}`,
SIEM API hidup, dan `wazuh-control status` menunjukkan daemon berjalan tanpa "not running".

### C. Pengerasan HTTP & metode bayar

| Cek | Ekspektasi |
|---|---|
| `X-Content-Type-Options` | `nosniff` |
| `X-Frame-Options` | `DENY` (anti clickjacking) |
| `Referrer-Policy` | `no-referrer` |
| `Cache-Control` pada `/api/` | `no-store` (token tidak tersimpan di cache) |
| `/api/payment-methods` | hanya `cod` aktif saat `demo_payments=false` |

Cek manual cepat:

```powershell
curl -sI http://127.0.0.1:8001/ | findstr /i "x-content x-frame referrer"
curl -sI http://127.0.0.1:8001/api/health | findstr /i cache
```

### D. Autentikasi end-to-end (bukti email benar-benar terkirim)

Skrip melakukan: minta kode → baca email dari **Mailpit** (`http://127.0.0.1:8025`) →
daftar dengan kode salah (harus 422) → daftar dengan kode benar (201) → masuk (200) →
`/api/auth/me` (200) → token dipakai dari User-Agent lain (harus **401**, sesi dicabut).

Setiap langkah tercatat; kode OTP **tidak** boleh muncul di respons API (diperiksa regex).

Cek manual: buka Mailpit, minta kode dari UI, lihat pesan masuk dalam hitungan detik.

### E. Throttle identitas

8 percobaan gagal → HTTP **429** dengan `Retry-After: 60`. Percobaan berikutnya dari
User-Agent berbeda tetap 429, membuktikan kunci tidak bisa diakali dengan mengganti perangkat.

### F. SIEM: deteksi nyata (bukan klaim)

Skrip mengirim satu gelombang serangan lalu menunggu alert muncul di
`/var/ossec/logs/alerts/alerts.json` (Wazuh membaca log berkala, jadi tunggu sampai 100 detik):

| Aksi | Rule | Level |
|---|---|---|
| 1× login gagal | `100300` | 3 |
| 6× gagal / 5 menit | `100301` | 10 |
| 9× gagal → identitas dikunci | `100311` | 7 |
| token dipakai perangkat lain | `100312` | 10 |

Demo visual di dashboard Wazuh (`https://127.0.0.1:8443`): buka **Security events**,
filter `rule.id:1003*`, tunjukkan kolom `data.username` dan `data.ip`.

### G. Perlindungan data

- Avatar hanya bisa dibaca pemilik (`404` untuk yang belum unggah).
- `/api/orders` mengembalikan pesanan milik sendiri saja.
- Akun pembeli memanggil `/api/admin/users` → **403**.
- Checkout dengan metode `card` saat mode demo mati → **422** (tidak menyimpan data kartu).

---

## Skenario demo di depan penguji (± 5 menit)

1. **Toko** — buka `http://127.0.0.1:8001`: nav radial, hero 3D, katalog.
2. **Daftar** — minta kode, tunjukkan email masuk di Mailpit (`:8025`), lalu daftar.
3. **Keamanan HTTP** — DevTools → Network → Response Headers: `nosniff`, `DENY`, `no-store`.
4. **Serangan** — jalankan di terminal:

   ```powershell
   for ($i=1; $i -le 9; $i++) {
     curl.exe -s -o NUL -X POST http://127.0.0.1:8001/api/auth/login `
       -H "Content-Type: application/json" -d '{\"username\":\"demo_serang\",\"password\":\"salah\"}'
   }
   ```

5. **SIEM** — buka Wazuh → Security events → filter `rule.id:1003*`; tunjukkan
   `100300` + `100301` (level 10) + `100311`, lengkap dengan username dan IP.
6. **Bukti cetak** — tunjukkan `docs/pengujian/LAPORAN-PENGUJIAN.md` (semua PASS + lampiran).

---

## Checklist sebelum dinyatakan siap

- [ ] `tools/verify_pbl.py` selesai dengan **0 FAIL**
- [ ] `LAPORAN-PENGUJIAN.md` tersimpan & (opsional) diekspor PDF untuk lampiran
- [ ] 9 container `running` setelah `docker compose up -d`
- [ ] Mailpit berisi email OTP (bukti SMTP berfungsi)
- [ ] Dashboard Wazuh menampilkan alert `1003xx` untuk demo
- [ ] `.env` **tidak** di-commit; `demo_payments=false` untuk mode ujian
- [ ] Tangkapan layar: beranda, panel auth, Mailpit, Security events, laporan

Opsional bila penguji meminta:

| Fitur | Cara mengaktifkan |
|---|---|
| Login Google | isi `GOOGLE_CLIENT_ID`/`GOOGLE_CLIENT_SECRET`, buat ulang container; tanpa itu UI menampilkan "· belum aktif" |
| Pembayaran QRIS/kartu (simulasi) | `DEMO_PAYMENTS=true` — **jangan** dipakai saat ujian, metode kartu sengaja mati |
| Email asli (bukan Mailpit) | `SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=587`, `SMTP_TLS_MODE=starttls`, App Password 16 karakter |

---

## Kalau ada yang merah

| Gejala | Penyebab | Tindakan |
|---|---|---|
| `B · Semua layanan` FAIL | stack belum naik | `docker compose up -d` lalu ulangi |
| `D · Email tidak sampai` | Mailpit mati / SMTP salah | `docker compose --profile mail up -d mailpit`; cek `SMTP_HOST` |
| `F · 100300` FAIL | log toko tidak terbaca Wazuh | cek `localfile /store-security/store-security.log` + mount volume |
| `F · 100301` FAIL | alert belum diproses (delay) | tunggu 1–2 menit, ulangi `verify_pbl.py --no-siem` lalu cek `alerts.json` |
| `E · 429` tidak muncul | database throttle baru direset | ulangi; kunci butuh 8 kegagalan dalam 15 menit |
| tes UI gagal | Chrome tidak ditemukan | set `CHROME_BIN` ke `chrome.exe` |

Catatan: skrip membuat akun uji `uji.pbl.<epoch>`, `uji_throttle_*`, `uji_wazuh_*` di
database lab. Hapus dengan `sqlite3` di container bila ingin database bersih sebelum sidang:

```powershell
docker exec srs-siem-storefront-1 python -c "import sqlite3;c=sqlite3.connect('/store-data/store.db');c.execute(\"DELETE FROM store_users WHERE username LIKE 'uji%'\");c.commit()"
```