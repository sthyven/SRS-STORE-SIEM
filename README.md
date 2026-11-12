# SRS-STORE-SIEM: SRS STORE + SIEM Lab

Project ini menjalankan dua aplikasi terpisah dalam satu Docker Compose:

- **SRS STORE e-commerce** — katalog, akun customer/admin, ulasan, keranjang, checkout, unggah bukti pembayaran, approval, dan laporan transaksi.
- **SRS SIEM** — dashboard Wazuh untuk pemantauan log Nginx dan MySQL melalui Fluent Bit.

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

1. Daftar customer melalui halaman toko; password disimpan dalam bentuk hash. Login gagal, login admin, dan tindakan admin dicatat dalam `store-security.log` pada volume data toko.
2. Cari atau filter katalog, buka detail produk, lalu masukkan produk ke tas dan lanjutkan ke checkout.
3. Buka **Pesanan** untuk mengunggah bukti transfer PDF/PNG/JPEG/WebP (maks. 7 MB). Status transaksi dapat dilacak di halaman tersebut.
4. Admin masuk dengan akun awal dari `.env`, lalu membuka **Ruang admin → Pesanan & pembayaran** untuk memeriksa bukti dan menyetujui/menolak. Penolakan harus disertai alasan dan customer dapat mengunggah ulang.
5. Produk/foto dikelola di tab **Produk**. Akun dapat dinonaktifkan di tab **Akun**. Tab **Laporan** mengekspor transaksi berdasarkan rentang tanggal ke PDF atau Excel.
6. Customer hanya dapat mengulas produk yang pernah dibeli pada pesanan yang telah disetujui.

Foto bukti pembayaran disimpan privat dalam volume toko dan hanya dapat dibuka oleh pemilik pesanan atau admin. Foto produk yang diunggah dibatasi ke PNG/JPEG/WebP.

## Pengujian

```powershell
python -m pip install -r requirements-test.txt
python -m unittest store.test_store -v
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

Request tersebut menghasilkan HTTP 403, masuk ke log Nginx, diteruskan Fluent Bit ke Wazuh, lalu muncul sebagai alert dengan rule lokal. Akses web dari browser host menggunakan alamat gateway lab dan memang dikecualikan dari aturan blok.

## Respons firewall terisolasi

Respons otomatis **mati secara default** (`AUTO_BLOCK_ENABLED=false`). Uji alur log dan rule terlebih dahulu. Untuk mengaktifkannya, ubah nilai di `.env` menjadi `true`, lalu jalankan:

```powershell
docker compose up -d --force-recreate siem-api
docker compose --profile tools run --rm lab-client http://nginx/restricted
```

Rule lokal hanya menandai event 403 dengan grup `lab_auto_block`; backend juga mensyaratkan level minimal dan IP sumber berada di `LAB_BLOCK_CIDRS`, serta menolak alamat service/gateway. Alamat percobaan di lab adalah `172.29.0.40`. Firewall API berada di network namespace container Nginx dengan `NET_ADMIN`; API tidak memiliki kapabilitas atau rute untuk mengubah firewall host. Untuk mengosongkan aturan uji, hentikan dan buat ulang container Nginx:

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
