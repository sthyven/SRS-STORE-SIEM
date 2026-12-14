# JS-05 — Instalasi Wazuh all-in-one di VM SIEM (panduan kerja + temuan)

Dokumen kerja untuk **RKS301 JS-05 (Milestone 2: Instalasi SIEM Wazuh)**.
Isinya: kondisi lab yang **sudah saya periksa sendiri** (bukan asumsi), langkah yang
masih harus dikerjakan di dalam VM, cara membuka dashboard dari desktop Windows,
dan pemetaan tiap langkah ke kolom bukti di lembar laporan JS-05.

Pemeriksaan terakhir: **15 Des 2026, 00:20–00:35 WIB**. Saat itu **2 VM menyala**:
`fw-core` dan `siem`.

---

## 0. Ringkasan kondisi (terverifikasi)

| Hal | Temuan | Bukti / cara cek |
|---|---|---|
| **RAM VM `siem`** | **20.172 MB (≈19,7 GiB)** — lebih besar dari RAM host | `memsize` di `siem/siem.vmx` |
| **RAM host** | **14,9 GiB total, bebas 0,9 GiB, beban 94 %** | `GlobalMemoryStatusEx` (skrip Python) |
| Artinya | VM meminta RAM melebihi kapasitas host → guest dipaksa *swap* ke disk selama ±24 jam. Ini penjelasan paling masuk akal kenapa konsol Ubuntu terasa mati/lelet dan dashboard tidak pernah muncul. | — |
| `fw-core` (OPNsense 26.7) | Sudah **terpasang di disk** dan berjalan: LAN `em1` **10.10.11.1/24**, OPT1 `em2` 10.10.12.1/24, OPT2 `em3` 10.10.13.1/24, WAN `em0` **192.168.84.132/24 (DHCP)** | tangkapan konsol VNC `127.0.0.1:5905` |
| Jaringan VMnet11 | subnet **10.10.11.0/255.255.255.0**, `UseAdapter = 0` → **tidak ada adapter host** | `reg query HKLM\SOFTWARE\VMware, Inc.\VMnetLib\VMnetConfig\vmnet11` |
| Adapter di Windows | hanya **VMnet1 (192.168.179.1)** dan **VMnet8 (192.168.84.1)** | `ipconfig` |
| DHCP VMware | **tidak ada seksi vmnet11/12/13** di `vmnetdhcp.conf` → zona lab **tidak punya DHCP** | `C:\ProgramData\VMware\vmnetdhcp.conf` |
| Konsekuensi | Setiap VM di zona SOC **wajib IP statis**; VM hasil Easy Install (yang mengharap DHCP) akan **tanpa IPv4** → `apt` gagal, dashboard tak ada | kombinasi 2 baris di atas |
| VM `siem` (baru) | 4 vCPU, **20 GiB RAM**, **1 disk 20 GB** (≈21 GB), adapter VMnet11, dibuat 13 Des 22:28 lewat Easy Install Ubuntu 26.04, user `stepen` | `siem.vmx`, `siem.vmdk` (`8323072×5 + 327680` sektor) |
| VM `soc-siem` (lama) | 4 vCPU, **8 GiB RAM**, Ubuntu sudah terpasang sejak 23 Okt (≈950 MB terpakai, belum ada Wazuh), adapter VMnet11, **mati** | `soc-siem.vmx`, ukuran extent `.vmdk` |
| Web GUI OPNsense dari host | **tidak terbuka**: `https://192.168.84.132` timeout 8 s (port 443 & 80 → kode `000`) | `curl -k` dari host |
| Wazuh 4.9 — OS didukung | Ubuntu 16.04/18.04/**20.04/22.04/24.04** — **26.04 belum ada di daftar** | `wazuh-install.sh` 4.9, fungsi `check_dist` |
| Perilaku installer pada OS tak terdaftar | `check_dist` hanya **memberi peringatan** (`notsupported=1` → log), **tidak berhenti**. Yang benar-benar menghentikan instalasi adalah cek hardware: RAM `< 3,7 GiB` atau core `< 2` → harus pakai `-i` | `wazuh-install.sh` baris 954–1044 dan 2913 |

**Tiga hal yang paling menentukan:** (1) RAM VM melebihi RAM host, (2) zona SOC tidak
punya DHCP sehingga IP harus diisi statis, (3) host tidak punya adapter di VMnet11
sehingga desktop tidak bisa membuka dashboard.

---

## 1. Pilih satu VM SIEM (jangan dua-duanya)

Laporan JS-05 menyebut **`soc-siem`, 4 vCPU, 8 GiB RAM**. Jadi:

| Pilihan | Kapan dipakai | Yang harus diubah |
|---|---|---|
| **`soc-siem`** (disarankan) | Ubuntu sudah terpasang, RAM 8 GiB sudah sesuai laporan | tambahkan disk data 60 GB, set IP statis, pasang Wazuh |
| `siem` (baru) | kalau kamu hanya ingat kata sandi VM ini | **turunkan RAM 20172 → 8192 MB** (VM harus dimatikan dulu), tambah disk 60 GB, set IP statis |

Setelah memilih, **matikan/nonaktifkan yang lain** supaya tidak dua SIEM di satu zona
dan tidak menghabiskan RAM host.

> Catatan RAM: host hanya punya 14,9 GiB. Memberi 20 GiB ke satu VM membuat host
> memindahkan halaman memori VM ke disk terus-menerus. 8 GiB (sesuai spesifikasi
> Wazuh untuk 1–25 agen) sudah lebih dari cukup.

---

## 2. Langkah 1 — beri IP statis 10.10.11.10/24

Login ke console VM di VMware, buka terminal.

**Ubuntu Desktop (NetworkManager / hasil Easy Install):**

```bash
nmcli -t -f NAME,DEVICE con show                 # lihat nama koneksi, mis. "Wired connection 1"
sudo nmcli con mod "Wired connection 1" \
  ipv4.method manual ipv4.addresses 10.10.11.10/24 \
  ipv4.gateway 10.10.11.1 ipv4.dns 10.10.11.1
sudo nmcli con up "Wired connection 1"
```

**Ubuntu Server (netplan)** — ganti `ens33` dengan nama antarmuka dari `ip -br link`:

```bash
sudo cp docs/lab-soc/scripts/00-netplan-static.yaml /etc/netplan/50-soc-siem.yaml  # sesuaikan ens33
sudo netplan apply
```

Verifikasi (harus lolos semua sebelum lanjut):

```bash
ip -br addr                       # harus ada 10.10.11.10/24
ip -4 route show default          # harus via 10.10.11.1
ping -c2 10.10.11.1               # gateway fw-core
getent hosts packages.wazuh.com   # DNS lewat Unbound di fw-core
```

Kalau `ping 10.10.11.1` gagal: pastikan adapter VM = **Custom VMnet11**, dan `fw-core`
menyala. Kalau DNS gagal tapi ping gateway lolos: `resolvectl dns <iface> 10.10.11.1`.

---

## 3. Langkah 2 — cek/ tambah ruang disk

Wazuh all-in-one menulis data indexer ke `/var/lib/wazuh-indexer`. Rekomendasi resmi
**50 GB** untuk 90 hari data; disk 20 GB hanya cukup untuk lab sangat kecil.

```bash
df -hT / /var
lsblk -o NAME,SIZE,FSTYPE,MOUNTPOINTS
```

Kalau kurang: matikan VM → **VM → Settings → Add → Hard Disk → 60 GB** → nyalakan →
`lsblk` akan menampilkan `sdb` baru, lalu mis.:

```bash
sudo parted /dev/sdb mklabel gpt mkpart primary ext4 0% 100%
sudo mkfs.ext4 /dev/sdb1
sudo mkdir -p /var/lib/wazuh-indexer && sudo mount /dev/sdb1 /var/lib/wazuh-indexer
echo "UUID=$(sudo blkid -s UUID -o value /dev/sdb1) /var/lib/wazuh-indexer ext4 defaults 0 2" | sudo tee -a /etc/fstab
```

---

## 4. Langkah 3 — pasang Wazuh (satu perintah)

```bash
sudo apt update && sudo apt install -y curl
cd /root
curl -sSO https://packages.wazuh.com/4.9/wazuh-install.sh
sudo bash ./wazuh-install.sh -a
```

Kalau skrip ada di repo ini:

```bash
sudo bash docs/lab-soc/scripts/10-install-wazuh-aio.sh    # cek prasyarat + install + ringkasan
```

Atau ambil langsung dari GitHub (repo publik, tanpa login) di dalam VM:

```bash
BASE=https://raw.githubusercontent.com/sthyven/SRS-STORE-SIEM/main/docs/lab-soc/scripts
for f in 10-install-wazuh-aio.sh 20-verify-wazuh.sh 30-first-alert-test.sh; do curl -fsSLO "$BASE/$f"; done
sudo bash 10-install-wazuh-aio.sh
```

Yang dihasilkan: `wazuh-indexer`, `wazuh-manager`, `wazuh-dashboard`, `filebeat`
terpasang, sertifikat self-signed dibuat, dan kata sandi admin dicetak di akhir
(berkas `wazuh-install-files.tar`).

- **Ubuntu 26.04** akan memunculkan peringatan "does not match the list of recommended
  systems" — itu peringatan, bukan kegagalan (lihat §0). Kalau paket gagal dipasang,
  pindah ke **Ubuntu 24.04 LTS**; itu jalur yang didukung.
- `-i` **tidak** dipakai di sini: `-i` hanya mematikan cek hardware, sedangkan
  cek distribusi tetap memberi peringatan. RAM 8 GiB / 4 core sudah lolos cek.

Kalau instalasi terputus di tengah: `sudo bash ./wazuh-install.sh -u` (uninstall),
lalu ulangi. Jangan menjalankan `-a` dua kali di atas instalasi yang setengah jadi.

---

## 5. Langkah 4 — verifikasi terukur

```bash
sudo bash docs/lab-soc/scripts/20-verify-wazuh.sh    # menulis /root/js-05-evidence.txt
```

Isi minimum yang harus terlihat:

```bash
for s in wazuh-indexer wazuh-manager wazuh-dashboard; do systemctl is-active $s; done   # active ×3
ss -lntp | grep -E ':(443|1514|1515|55000|9200)\b'
sudo /var/ossec/bin/wazuh-control status
PW=$(sudo tar -O -xvf /root/wazuh-install-files.tar wazuh-install-files/wazuh-passwords.txt \
     | grep -A1 "indexer_username: 'admin'" | awk -F"'" '/indexer_password/{print $2}')
curl -sk -u "admin:$PW" https://127.0.0.1:9200/_cluster/health?pretty    # status: green
```

`status: yellow` masih normal untuk single-node indexer; `red` berarti indexer bermasalah.

---

## 6. Langkah 5 — buka dashboard dari desktop Windows

Ini pertanyaan terakhir yang belum terjawab ("ini gimana aku pakai desktop").
Akarnya: **host tidak punya adapter di VMnet11** (`UseAdapter = 0`), jadi Windows
tidak punya rute ke `10.10.11.0/24` sama sekali.

### Cara A — adapter host di VMnet11 (paling cepat, ±1 menit)

1. VMware Workstation → **Edit → Virtual Network Editor → Change Settings** (UAC).
2. Pilih **VMnet11** (host-only, 10.10.11.0/24) → centang
   **“Connect a host virtual adapter to this network”** → **Apply**.
3. Windows: `ncpa.cpl` → **VMware Network Adapter VMnet11** → IPv4 → manual:
   IP **10.10.11.50**, mask 255.255.255.0, gateway **10.10.11.1**, DNS 10.10.11.1.
   ⚠️ Jangan biarkan VMware memberi `10.10.11.1` — IP itu milik `fw-core` (konflik).
4. Buka **https://10.10.11.10** → terima sertifikat self-signed → login `admin`.

Batasannya (tulis di laporan): lalu lintas `10.10.11.50 → 10.10.11.10` berada di
**subnet yang sama**, jadi **tidak melewati `fw-core`** dan **tidak difilter firewall**.
Cocok untuk kerja cepat, lemah sebagai bukti KM-1.

### Cara B — host di Zona Klien, akses lewat firewall (sesuai KM-1)

1. Sama seperti A, tetapi centang adapter host untuk **VMnet13** (10.10.13.0/24);
   beri host **10.10.13.50/24**, gateway **10.10.13.1**.
2. Di `fw-core`: **Firewall → Rules → OPT2 (Client)** → **Add**:
   Action **Pass**, Interface OPT2, TCP/IPv4, Source `10.10.13.50`,
   Destination `10.10.11.10`, Destination port **443**, Description
   “analis → dashboard Wazuh”. Simpan → **Apply changes**.
3. Buka **https://10.10.11.10** dari desktop.

Dengan cara B semua paket melewati OPNsense, jadi **aturan dan log firewall bisa
dijadikan bukti** (Firewall → Log Files → filter `10.10.11.10:443`). Ini nilai tambah
untuk KM-1 dan lebih jujur daripada “dashboard terbuka” saja.

> Web GUI OPNsense **tidak bisa** dibuka dari host lewat WAN (`https://192.168.84.132`
> timeout — sudah saya uji). Konfigurasi firewall dilakukan dari **konsol VMware**
> `fw-core` (menu OPNsense) atau setelah Cara A/B memberi host akses ke zona lab.

---

## 7. Langkah 6 — alert pertama (Bukti 3)

```bash
sudo bash docs/lab-soc/scripts/30-first-alert-test.sh 3
```

Skrip membuat **3 kegagalan autentikasi `sudo` lokal** (tercatat di `/var/log/auth.log`,
dipantau manager sebagai `agent.id 000`), menunggu 10 detik, lalu mencetak alert yang
**benar-benar muncul** di `/var/ossec/logs/alerts/alerts.json` beserta `rule id`,
`level`, dan `location`.

Alternatif manual (kalau tidak mau pakai skrip):

```bash
for i in 1 2 3; do echo "salah$i" | sudo -S -k true; done
sleep 10
sudo tail -n 5 /var/log/auth.log
sudo tail -n 5 /var/ossec/logs/alerts/alerts.json
```

Di dashboard: **Threat Hunting → Events**, filter `agent.id: 000` dan rentang waktu
sempit di sekitar jam uji. Salin **rule id dari hasil aktual** — jangan menyalin contoh
dari modul.

---

## 8. Pemetaan ke lembar laporan JS-05

| Bukti di lembar | Perintah / tindakan | Berkas hasil |
|---|---|---|
| **1A** spesifikasi VM + hostname/IP/disk | `hostnamectl; ip -br addr; lsb_release -ds; lsblk -o NAME,SIZE,FSTYPE,MOUNTPOINTS; df -hT` (sudah ikut di skrip 10 §0/§1) | tempel ke baris 59 draf |
| **1B** akhir installer | baris akhir `wazuh-install.sh -a`: `INFO: Installation finished.` — **tutupi kata sandi admin** | tangkapan layar |
| **2A** status 3 layanan | `sudo systemctl status --no-pager wazuh-manager wazuh-indexer wazuh-dashboard` | `/root/js-05-evidence.txt` |
| **2B** dashboard terbuka | `https://10.10.11.10` di peramban desktop, URL terlihat | tangkapan layar |
| **3** alert pertama | keluaran `30-first-alert-test.sh` + detail event di dashboard | `/root/js-05-alert-test.txt` + tangkapan layar |
| Kendala & penyelesaian | pakai tabel §0 dan §9 (gejala → penyebab → tindakan → hasil uji ulang) | — |

Untuk draf `JS-05 Milestone 2 Wazuh - Draf.docx`: isi `[isi]` hanya dari keluaran di
atas. Yang **tidak** boleh diklaim sebelum terlihat: IP aktif, versi paket Wazuh,
status layanan, dan rule id.

---

## 9. Kendala yang sudah terbukti + penyelesaian

| Gejala | Penyebab terverifikasi | Tindakan |
|---|---|---|
| Konsol Ubuntu sangat lambat / seolah mati | VM diberi 20 GiB RAM, host hanya 14,9 GiB (bebas 0,9 GiB) | matikan VM, turunkan RAM ke 8192 MB, nyalakan lagi |
| VM tidak punya IP, `apt update` gagal | VMnet11 tanpa DHCP dan guest mengharap DHCP | IP statis 10.10.11.10/24 (langkah 1) |
| Dashboard tidak bisa dibuka dari desktop | host tanpa adapter VMnet11 (`UseAdapter = 0`) | cara A/B (langkah 5) |
| Web GUI OPNsense tidak terbuka dari host | akses WAN 443 tertutup (uji: timeout) | kelola dari konsol VMware |
| “Settingan fw-core hilang” (keluhan lama) | dulu OPNsense jalan dari ISO (live mode) | **sudah beres**: sekarang boot dari disk, IP LAN/OPT tampil di konsol |
| Installer berhenti soal hardware | RAM `< 3,7 GiB` atau core `< 2` | penuhi RAM ≥ 4 GiB, atau `-i` |
| Ubuntu 26.04 diperingatkan installer | di luar daftar OS Wazuh 4.9 | lanjutkan (peringatan saja) atau pakai 24.04 LTS |
| Indexer cepat penuh | disk sistem 20 GB | disk data 60 GB di `/var/lib/wazuh-indexer` |

---

## 10. Yang tidak bisa dikerjakan tanpa kamu

Semua langkah di atas butuh **login ke dalam VM** (kata sandi `stepen` hanya kamu yang
tahu), dan langkah 5 butuh **hak Administrator Windows** (UAC untuk Virtual Network
Editor). Karena itu run ini berhenti di: skrip siap pakai + diagnosis terverifikasi.
Tiga perintah setelah login menuntaskan seluruh lab:

```bash
BASE=https://raw.githubusercontent.com/sthyven/SRS-STORE-SIEM/main/docs/lab-soc/scripts
for f in 10-install-wazuh-aio.sh 20-verify-wazuh.sh 30-first-alert-test.sh; do curl -fsSLO "$BASE/$f"; done
sudo bash 10-install-wazuh-aio.sh      # pasang
sudo bash 20-verify-wazuh.sh           # bukti 2A
sudo bash 30-first-alert-test.sh 3     # bukti 3
```

Ketiga skrip sudah lolos `bash -n`; logika ekstraksi kata sandi dan penyaring alert
sudah diuji dengan berkas tiruan berformat asli Wazuh (`indexer_username/indexer_password`,
`rule.id/rule.level`, timestamp `+0700`).

Referensi:
[1] https://documentation.wazuh.com/4.9/quickstart.html (kebutuhan 4 vCPU / 8 GiB / 50 GB,
daftar OS, perintah `wazuh-install.sh -a`) ·
[2] `wazuh-install.sh` 4.9 (`check_dist`, `checks_health`, opsi `-i`) ·
[3] konsol `fw-core` dan berkas `vmnetdhcp.conf`, `netmap.conf`, registry `VMnetConfig\vmnet11`.
