# UMBRELLA STORE + SIEM Lab

Project ini menjalankan dua aplikasi terpisah dalam satu Docker Compose:

- **UMBRELLA STORE e-commerce** — katalog, akun pembeli/penjual/kurir/admin, ulasan, checkout, pelacakan pesanan, dan laporan transaksi.
- **SRS SIEM** — dashboard Wazuh untuk pemantauan log Nginx, MySQL, dan event autentikasi toko melalui Fluent Bit.

Kedua aplikasi menggunakan database dan port yang terpisah. Respons firewall SIEM hanya mengubah iptables pada network namespace Nginx di lab ini, tidak menyentuh firewall Windows/host.

## Prasyarat

- Docker Desktop dengan Docker Compose v2 dan backend WSL 2.
- Alokasikan sedikitnya 4 CPU, 8 GB RAM, dan 50 GB ruang disk untuk stack Wazuh single-node.
- Jalankan stack hanya pada komputer/lab yang Anda kelola. Tidak ada port layanan yang dibuka ke jaringan publik; UI dipublikasikan di loopback.

## Persiapan di Windows

Dari PowerShell di folder project:

```powershell
.\setup-lab.ps1
docker compose up -d --build
docker compose ps
```

Script pertama membuat `.env` berisi secret acak lokal, membuat hash akun internal Wazuh, dan menyiapkan sertifikat TLS. Password admin awal tersimpan di `.env` sebagai `INITIAL_ADMIN_PASSWORD`. Jangan commit atau membagikan file tersebut. Jika `.env` sudah ada, script mempertahankannya.

Buka:

- SRS STORE: <http://127.0.0.1:8001>
- SRS SIEM: <http://127.0.0.1:8000>
- Wazuh dashboard: <https://127.0.0.1:8443>
- Contoh Nginx lab: <http://127.0.0.1:18080>

Gunakan `INITIAL_ADMIN_USERNAME` dan `INITIAL_ADMIN_PASSWORD` dari `.env` untuk masuk ke SRS STORE sebagai admin dan ke SIEM sebagai analis. Database serta sesi kedua aplikasi terpisah. Akun customer dibuat melalui tombol **Masuk → Daftar** di SRS STORE. Akun yang didaftarkan di SIEM tetap akun analis SIEM.
Untuk Wazuh dashboard, gunakan `INDEXER_USERNAME` dan `INDEXER_PASSWORD`. Browser akan menampilkan peringatan sertifikat self-signed untuk dashboard lokal.

## Alur e-commerce

1. Daftar sebagai pembeli melalui halaman toko; password disimpan dalam bentuk hash dan wajib memakai kombinasi huruf besar/kecil, angka, serta simbol. Setelah lima percobaan password salah, login akun dikunci sementara. Login gagal, akses admin, dan tindakan admin dicatat dalam `store-security.log` pada volume data toko.
2. Cari atau filter katalog, buka detail produk, lalu masukkan produk ke tas dan lanjutkan ke checkout.
3. Checkout baru tidak memerlukan bukti pembayaran. Stok dikurangi saat pesanan dibuat. COD tersedia tanpa gateway dan dibayar ketika pesanan diterima; QRIS, kartu debit/kredit, dan gerai ritel hanya tersedia dalam mode demo. Lihat [kontrak pembayaran dan persyaratan gateway](docs/store-payments.md).
4. Admin menugaskan penjual/kurir di **Ruang admin**. Pesanan prabayar muncul di dasbor penjual yang ditugaskan setelah status berubah menjadi lunas; pesanan COD muncul sebelum pembayaran.
5. Pembeli dapat melihat status, resi, dan percakapan dari **Pesanan Saya**. Penjual dan kurir memperbarui status melalui dasbor kerja. Admin tetap dapat membuka bukti transfer lama jika diperlukan.
6. Produk/foto dikelola di tab **Produk**. Akun dapat dinonaktifkan di tab **Akun**. Tab **Laporan** mengekspor transaksi berdasarkan rentang tanggal ke PDF atau Excel. Pembeli hanya dapat mengulas produk yang telah dibayar.

Bukti pembayaran pesanan lama disimpan privat dalam volume toko dan hanya dapat dibuka oleh pemilik pesanan atau admin. Foto produk yang diunggah dibatasi ke PNG/JPEG/WebP.

### Email verifikasi pendaftaran

Isi `SMTP_HOST` dengan hostname penyedia SMTP (tanpa skema URL), dan `SMTP_FROM` dengan alamat pengirim yang diizinkan penyedia (tanpa nama tampilan). Gunakan `SMTP_TLS_MODE=starttls` (default, port 587) atau `SMTP_TLS_MODE=implicit` (TLS sejak koneksi dibuka, default port 465). Isi `SMTP_PORT` hanya jika perlu mengganti port. Sertifikat dan hostname selalu diverifikasi; tidak ada mode plaintext.

Isi `SMTP_USERNAME` dan `SMTP_PASSWORD` di `.env` dengan kredensial SMTP penyedia. Jika penyedia, seperti Gmail, mensyaratkan password aplikasi, gunakan password aplikasi, bukan password login biasa. Kosongkan keduanya hanya jika relay memang mengizinkan pengiriman tanpa autentikasi. Jangan commit `.env` atau bagikan kredensial. Setelah mengubah `.env`, jalankan `docker compose up -d --build --force-recreate storefront` agar container memakai konfigurasi terbaru. Jika menjalankan Uvicorn langsung, ekspor variabel tersebut terlebih dahulu; aplikasi tidak membaca `.env` secara otomatis.

Jika permintaan kode gagal dengan HTTP 503, periksa `store-security.log` pada volume toko: `smtp_configuration_invalid` berarti konfigurasi tidak lengkap atau tidak valid, dan `smtp_delivery_failed` mencatat tahap kegagalan (`connect`, `starttls`, `auth`, atau `send`) tanpa isi email atau kredensial. Periksa akses jaringan ke host/port SMTP dari container serta izin akun untuk mengirim dari `SMTP_FROM`. Jika permintaan berhasil tetapi email tidak terlihat, periksa folder spam dan status pengiriman pada penyedia; penerimaan oleh server SMTP tidak menjamin email masuk inbox.

Kode enam digit berlaku 10 menit, maksimal lima tebakan per kode, dan pengiriman ulang dibatasi 60 detik. Kode disimpan sebagai HMAC dengan secret aplikasi, tidak dikembalikan melalui API, dan dikonsumsi setelah pendaftaran berhasil. Akun lama tetap dapat masuk tanpa SMTP. Jalankan `uv run --no-project --python 3.13 --with-requirements requirements-test.txt python -m unittest store.test_otp -v` untuk menguji alur tanpa mengirim email nyata.

**Kalau kode tidak pernah masuk**, urutannya begini:

1. Buka `http://127.0.0.1:8001/api/auth/providers`. `"smtp": false` berarti aplikasi memang belum punya konfigurasi pengirim; ini penyebab paling umum. Di UI, tombol **Kirim kode** otomatis nonaktif dan alasannya ditampilkan, bukan gagal diam-diam.
2. Kalau `"smtp": true`, lihat `store-security.log`: event `smtp_delivery_failed` menyebut tahap (`connect`, `starttls`, `auth`, atau `send`). `auth` berarti username/password salah atau penyedia memblokir login aplikasi biasa (Gmail perlu App Password 16 karakter dan verifikasi 2 langkah aktif). `connect` berarti host/port tidak dapat dihubungi dari container.
3. Pastikan `SMTP_FROM` sama dengan alamat akun yang dipakai. Gmail menolak pengirim yang tidak cocok dengan akun autentikasi.
4. Periksa folder Spam/Promosi. Penerimaan oleh server SMTP provider hanya berarti antrean, bukan inbox.

Mengubah `.env` tidak berpengaruh sebelum container dibuat ulang: `docker compose up -d --build --force-recreate storefront`. Pengiriman kini tidak lagi menahan lock tulis database; jika pengiriman gagal, kode lama dikembalikan dan pengguna dapat langsung mencoba lagi tanpa menunggu 60 detik.

#### Tanpa akun provider: mail catcher lokal

Untuk demo PBL atau pengujian alur pendaftaran tanpa Gmail, mail catcher Mailpit sudah menjadi bagian dari stack default:

```powershell
docker compose up -d mailpit
```

Lalu isi `.env`:

```text
SMTP_HOST=mailpit
SMTP_PORT=1025
SMTP_TLS_MODE=none
SMTP_FROM=no-reply@umbrella.local
SMTP_USERNAME=
SMTP_PASSWORD=
```

Buat ulang storefront (`docker compose up -d --build --force-recreate storefront`), minta kode, lalu buka <http://127.0.0.1:8025> untuk membaca kode enam digit. Mailpit hanya menerima pesan dari jaringan lab dan tidak mengirim email ke internet.

`SMTP_TLS_MODE=none` adalah satu-satunya pengecualian terhadap aturan TLS wajib, dan hanya diterima bila `SMTP_HOST` berupa `mailpit`/`localhost`/`127.0.0.1`/`::1`/`host.docker.internal` atau alamat IP privat. Untuk host publik seperti `smtp.gmail.com`, mode ini ditolak dengan HTTP 503 sebelum ada koneksi, sehingga kredensial tidak pernah terkirim tanpa enkripsi. Di luar demo, gunakan `starttls` atau `implicit`.

### Masuk dengan Google

Login Google bersifat opsional dan hanya aktif bila kredensial diisi. Panduan klik-per-klik ada di [docs/google-login.md](docs/google-login.md). Buat **OAuth client ID** berjenis *Web application* di Google Cloud Console, lalu tambahkan redirect URI yang persis sama dengan `STORE_PUBLIC_ORIGIN` + `/api/auth/google/callback`, misalnya `http://localhost:8001/api/auth/google/callback`. Isi `.env`:

```text
GOOGLE_CLIENT_ID=...apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=...
STORE_PUBLIC_ORIGIN=http://localhost:8001
```

`STORE_PUBLIC_ORIGIN` wajib `https` bila bukan loopback, karena cookie OAuth bersifat `Secure`. Alurnya memakai Authorization Code + PKCE, memverifikasi `state`, `nonce`, tanda tangan `id_token`, issuer, audience, dan `email_verified`. Akun Google baru dibuat sebagai **customer**; email yang sudah terdaftar di toko **tidak** dihubungkan otomatis (mencegah pengambilalihan akun lewat email yang kebetulan sama). Handoff sesi memakai cookie HttpOnly sekali pakai berumur 60 detik, sehingga token tidak pernah muncul di URL atau log. Event `google_login_failed` dan `register_success` (dengan `provider: google`) tercatat untuk SIEM.

### Event toko di SIEM

Store menulis JSON satu baris per event ke `/store-data/store-security.log`. Volume yang sama dipasang **read-only** ke `wazuh.manager` di `/store-security`, lalu dibaca Wazuh dengan `log_format json` (lihat `config/wazuh_manager/ossec.conf`). Tidak ada jalur tulis balik, dan token, password, kode OTP, serta isi email tidak pernah masuk log.

| Rule | Level | Event / kondisi |
|---|---|---|
| 100300 | 3 | `login_failed` |
| 100301 | 10 | 6× `login_failed` dari IP yang sama dalam 5 menit |
| 100302 | 7 | `login_locked` (akun terkunci sementara) |
| 100303 | 10 | `admin_access_denied` |
| 100309 | 10 | `role_access_denied` |
| 100304 | 8 | `google_login_failed` |
| 100305 | 5 | `smtp_configuration_invalid` |
| 100310 | 6 | `smtp_delivery_failed` (tahap `connect`/`starttls`/`auth`/`send`) |
| 100306 | 3 | `register_success` |
| 100307/100308 | 6 | perubahan peran / status akun oleh admin |

Aturan toko berada di `config/wazuh_manager/umbrella_store_rules.xml` dan dipasang terpisah dari `local_rules.xml`. Wazuh memakai regex sederhana untuk `<field>`, jadi setiap event punya rule sendiri dengan pola yang di-anchor (`^event$`) alih-alih alternasi. Aturan toko **tidak** dimasukkan ke grup `lab_auto_block`. Memblokir IP karena salah password akan membuat satu orang melumpuhkan jaringan bersama, jadi event toko hanya memicu alert. Eskalasi otomatis tetap hanya untuk rule Nginx 403 (`100101`). `store/test_siem.py` menjaga kontrak ini: log harus JSON dengan `event`/`timestamp`, pola rule harus ter-anchor, dan tidak ada rule toko yang menyentuh `lab_auto_block`.

## Tampilan Umbrella

- **Boot splash**: lambang payung tersusun dari delapan wedge sebelum antarmuka muncul; klik/tombol apa pun melewatinya, dan `prefers-reduced-motion` mempersingkatnya.
- **Radial navigation**: hub bulat di kiri (desktop) atau kiri-bawah (mobile). Item menyebar pada busur dengan radius dan jarak sudut yang dihitung ulang saat jumlah item atau lebar layar berubah, sehingga tidak pernah menumpuk. Di desktop ada gutter 114px supaya busur tidak menutupi konten.
- **Hero 3D**: `store/static/hero3d.js` merender lambang tiga dimensi dengan three.js yang di-vendor di `store/static/vendor/` (tanpa CDN saat runtime). Tanpa WebGL, gambar statis tetap tampil.
- **Animasi teks**: judul hero memakai isi gradasi "liquid" yang naik-turun; mati otomatis saat reduced-motion.

## Keamanan berlapis (Pyramid of Pain)

Memblokir IP hanya bertahan sampai penyerang berganti alamat. Karena itu penahanan utama di app memakai identitas, bukan IP:

| Lapisan | Perilaku |
|---|---|
| Per akun | 5 password salah → akun dikunci 15 menit (423) |
| Per identitas + perangkat | `store_throttle`: eskalasi 60s → 5m → 15m → 1jam setelah 8 kegagalan, dihitung dari `user:<nama>` dan `dev:<fingerprint>`. Berganti IP atau user-agent tidak mereset hitungan |
| Per sesi | `store_sessions.device_key` mengikat token ke perangkat pembuatnya. Token yang dipakai dari perangkat lain langsung mencabut sesi (401) dan dicatat `session_device_mismatch` |
| Artefak web | CSP (`default-src 'self'`, `object-src 'none'`, `frame-ancestors 'none'`), `nosniff`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, dan HTML `no-cache` agar build baru tidak tertahan cache |

Event baru muncul di SIEM sebagai rule **100311** (`login_throttled`), **100312** (`session_device_mismatch`), dan **100313** (tebak password terdistribusi: username sama dari ≥3 IP dalam 5 menit). Aturan toko tetap **tidak** masuk `lab_auto_block`; blokir IP otomatis hanya untuk 403 Nginx.

## Tema SIEM

Konsol SIEM memakai palet hitam-merah yang sama dengan toko (status "connected" memakai teal agar tetap terbaca sebagai sehat). Wazuh dashboard di-set `dark mode` lewat `config/wazuh_dashboard/opensearch_dashboards.yml`; perubahan itu berlaku setelah `docker compose up -d --force-recreate wazuh.dashboard`. Setelah mengubah rule, jalankan `docker compose restart wazuh.manager` lalu periksa `docker compose exec wazuh.manager grep -i "error.*1220" /var/ossec/logs/ossec.log`.

## Pengujian

```powershell
python -m pip install -r requirements-test.txt
python -m unittest firewall.test_firewall_api store.test_store store.test_otp store.test_social store.test_siem -v
node --test store/test_buyer_ui.mjs store/test_admin_ui.mjs
```

Tes memakai database sementara dan tidak mengubah data toko yang berjalan.

## Memeriksa alur log

```powershell
docker compose ps
docker compose logs -f wazuh.manager fluent-bit siem-api
```

Buka `/api/health` untuk memeriksa API. Di overview, sumber yang belum siap ditampilkan sebagai menunggu; dashboard tidak mengarang data. Untuk membuat satu event web dari jaringan lab tanpa mengaktifkan pemblokiran:

```powershell
docker compose --profile tools run --rm lab-client http://nginx/restricted
```

Request tersebut menghasilkan HTTP 403, masuk ke file bersama `lab-access.log`, diteruskan Fluent Bit dalam format RFC3164 agar Wazuh dapat mengenali IP sumber, lalu muncul sebagai alert dengan rule lokal. Akses web dari browser host menggunakan alamat gateway lab dan memang dikecualikan dari aturan blok.

## Respons firewall terisolasi

Respons otomatis **mati secara default** (`AUTO_BLOCK_ENABLED=false`). Uji alur log dan rule terlebih dahulu. Jika diaktifkan, auto-block hanya memproses alert Wazuh berlevel minimal dengan grup `lab_auto_block`, membatasi target ke `LAB_BLOCK_CIDRS`, dan melepas blokir otomatis setelah 60 menit. Pemblokiran manual oleh admin tidak memiliki batas waktu dan harus dibersihkan secara manual. Untuk mengaktifkan auto-block, ubah nilai di `.env` menjadi `true`, lalu jalankan:

```powershell
docker compose up -d --force-recreate siem-api
docker compose --profile tools run --rm lab-client http://nginx/restricted
```

Rule lokal hanya menandai event 403 dengan grup `lab_auto_block`; backend juga mensyaratkan level minimal dan IP sumber berada di `LAB_BLOCK_CIDRS`, serta menolak alamat service/gateway. Alamat percobaan di lab adalah `172.29.0.40`. Batas waktu auto-block disimpan sebagai komentar aturan iptables agar tetap kedaluwarsa setelah container firewall dimulai ulang. Firewall API berada di network namespace container Nginx dengan `NET_ADMIN`; API tidak memiliki kapabilitas atau rute untuk mengubah firewall host. Untuk mengosongkan aturan uji, hentikan dan buat ulang container Nginx:

```powershell
docker compose stop firewall nginx
docker compose rm -f firewall nginx
docker compose up -d nginx firewall
```

Jangan gunakan konfigurasi firewall ini pada host produksi atau jaringan yang tidak terisolasi.

## Metrik opsional

```powershell
docker compose --profile observability up -d
```

Grafana tersedia di <http://127.0.0.1:3000>. Username `admin`; password berada di `GRAFANA_PASSWORD` dalam `.env`. Prometheus dan endpoint metrik tidak dipublikasikan ke host.

## Penghentian

```powershell
docker compose down
```

Data disimpan dalam named volumes. `docker compose down -v` menghapus database dan data Wazuh secara permanen.

## Versi dan referensi

Stack Wazuh dipatok pada 4.12.0 untuk menjaga versi manager, indexer, dan dashboard tetap sama. Konfigurasi mengikuti deployment single-node Docker resmi Wazuh: [wazuh/wazuh-docker v4.12.0](https://github.com/wazuh/wazuh-docker/tree/v4.12.0/single-node). Bacalah dokumentasi lisensi dan deployment Wazuh sebelum mendistribusikan ulang atau memakai konfigurasi ini di luar lab.

## Batas validasi

API, autentikasi, dan UI dapat diuji lokal tanpa Docker. Pembuatan image, Compose, sertifikat Wazuh, pipeline log end-to-end, dan pemblokiran iptables perlu divalidasi pada mesin dengan Docker Desktop/WSL 2. Jika `vm.max_map_count` menghalangi Wazuh Indexer, ikuti pengaturan host yang direkomendasikan dalam dokumentasi Wazuh untuk Docker Desktop/WSL 2.

## Pipeline CI/CD

Workflow `.github/workflows/ci.yml` menjalankan tahap lint (ruff + shellcheck), unit test (pytest), build image, dan smoke test ke endpoint `/api/health` melalui satu pintu masuk: `ci.sh`. Pipeline dipicu oleh push maupun pull request ke `main`, tag rilis `v*`, dan tombol **Run workflow**; commit yang hanya menyentuh dokumentasi (`**.md`, `docs/**`) sengaja dilewati.
