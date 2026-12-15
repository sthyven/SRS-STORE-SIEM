# JS-05 — Instalasi Wazuh all-in-one di VM SIEM (panduan kerja + temuan)

Dokumen kerja untuk **RKS301 JS-05 (Milestone 2: Instalasi SIEM Wazuh)**.
Isinya: kondisi lab yang **sudah saya periksa sendiri** (bukan asumsi), langkah yang
masih harus dikerjakan di dalam VM, cara membuka dashboard dari desktop Windows,
dan pemetaan tiap langkah ke kolom bukti di lembar laporan JS-05.

Pemeriksaan terakhir: **15 Des 2026, 22:27–22:45 WIB** (0 VM menyala; disk & vmx dibaca
dari berkas) dan **15 Des 2026, 00:20–00:35 WIB** (saat itu 2 VM menyala).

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
| VM `soc-siem` (lama) | 4 vCPU, **8 GiB RAM**, **1 disk 20 GiB** (`8323072×5 + 327680` sektor = 41.943.040 sektor), `scsi0:1` hanya vmdk **8 MB** (bukan disk data), Ubuntu terpasang sejak 23 Okt, adapter VMnet11, **mati** | `soc-siem.vmx`, deskriptor `Ubuntu 64-bit-cl1.vmdk` |
| Disk data 60 GB | **belum ada di kedua VM** — klaim "dua disk 20 GiB + 60 GiB" pada draf laporan perlu dikoreksi atau disknya ditambahkan dulu | `grep scsi` pada `*.vmx` + deskriptor `.vmdk` |
| Web GUI OPNsense dari host | **tidak terbuka**: `https://192.168.84.132` timeout 8 s (port 443 & 80 → kode `000`) | `curl -k` dari host |
| Wazuh 4.9 — OS didukung | Ubuntu 16.04/18.04/**20.04/22.04/24.04** — **26.04 belum ada di daftar** | `wazuh-install.sh` 4.9, blok `check_dist` baris 980–990 |
| Wazuh 4.14 — OS didukung | Ubuntu 16.04/18.04/20.04/22.04/24.04/**26.04** (ditambah RHEL 10, Rocky 9.4, AL2023) | `wazuh-install.sh` 4.14, blok `check_dist` baris 1038–1048; daftar resmi di baris 1057 |
| **Konsekuensi untuk VM `siem` (Ubuntu 26.04)** | pakai **`WAZUH_VERSION=4.14`** (bawaan skrip sekarang), jangan 4.9 | dua baris di atas |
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

## 3. Langkah 2 — cek/ tambah ruang disk (termasuk kasus `vgs: command not found`)

Wazuh all-in-one menulis data indexer ke `/var/lib/wazuh-indexer`. Rekomendasi resmi
**50 GB** untuk retensi 90 hari; disk 20 GB hanya cukup untuk lab sangat kecil.

Ringkasan situasi di mesin ini (diperiksa 15 Des 2026): **tidak ada disk 60 GB** di
`siem` maupun `soc-siem`. Keduanya hanya punya satu disk 20 GiB. Jadi ruang data harus
diambil dari salah satu: (a) menambah disk 60 GB di VMware, atau (b) memperluas LVM
bila instalasi memakai LVM. Keduanya dikerjakan otomatis oleh `05-preflight.sh`
(lihat bawah) — tetapi hanya kalau disknya memang sudah ditambahkan atau ruang LVM-nya ada.

### Mengapa `sudo vgs` menjawab `command not found`

`vgs` adalah alat dari paket **`lvm2`**. Di Ubuntu Server, `lvm2` **tidak otomatis
terpasang** bila instalasi tidak memakai LVM. Jadi pesan itu berarti salah satu:

1. sistem **tidak memakai LVM** → `vgs` memang tidak relevan, atau
2. sistem **memakai LVM** tetapi `lvm2` belum dipasang (mis. instalasi minimal) →
   cukup `sudo apt install -y lvm2`.

Pembeda paling murah, tanpa memasang apa pun:

```bash
lsblk -o NAME,SIZE,TYPE,FSTYPE,MOUNTPOINTS | grep -i lvm   # ada baris lvm/LVM2_member?
findmnt -T /var                                            # /var ditampung apa?
```

### Jalur A — ada LVM (`lvm`/`LVM2_member` muncul)

```bash
sudo apt update && sudo apt install -y lvm2        # hanya kalau vgs belum ada
sudo vgs                                           # lihat VFree
sudo lvs -o lv_path,lv_size,vg_name
```

Kalau **`VFree` ≥ 40 GiB** (berarti ada ruang belum dibagikan ke LV):

```bash
sudo lvextend -r -L +40G /dev/ubuntu-vg/ubuntu-lv   # sesuaikan nama VG/LV dari lvs
df -h /var
```

Kalau `VFree` kecil, ruang harus datang dari disk baru (jalur B bagian disk).

### Jalur B — tidak ada LVM, ambil dari disk baru

1. Matikan VM → **VM → Settings → Add → Hard Disk → 60 GB** → nyalakan.
2. `lsblk -o NAME,SIZE,TYPE,FSTYPE,MOUNTPOINTS` → cari disk baru (mis. `sdb`, 60 G,
   `TYPE=disk`, tanpa partisi).
3. Jalankan skrip yang sudah menyiapkan semuanya (partisi GPT + ext4 + mount +
   `/etc/fstab` berbasis UUID):

```bash
sudo bash 05-preflight.sh               # periksa dulu: skrip menampilkan disk kandidat
sudo bash 05-preflight.sh --apply --yes # format + mount; hanya pada disk kosong
```

Skrip **menolak** disk yang sudah punya partisi, signature filesystem/LVM, atau yang
menampung `/` maupun `/var` — termasuk kasus root di seluruh disk (tanpa tabel
partisi). Bila ada beberapa disk kosong, yang **terbesar** dipilih. Disk < 20 GB
diabaikan. Tanpa `--apply` skrip tidak menulis apa pun.

Verifikasi hasilnya:

```bash
findmnt /var/lib/wazuh-indexer        # harus menunjuk /dev/sdX1
df -hT /var/lib/wazuh-indexer         # ≥ 40 GB bebas
grep wazuh-indexer /etc/fstab         # baris UUID=... (bertahan setelah reboot)
```

Catatan kepemilikan: paket Wazuh membuat `wazuh-indexer` user saat instalasi. Bila
mount dilakukan **sebelum** instalasi, `10-install-wazuh-aio.sh` menyerahkan
kepemilikan direktori ke user itu di akhir proses. Bila mount dilakukan **sesudah**
instalasi, jalankan:

```bash
sudo chown -R wazuh-indexer:wazuh-indexer /var/lib/wazuh-indexer
sudo systemctl restart wazuh-indexer
```

Alternatif manual kalau tidak ingin memakai skrip: `parted /dev/sdb mklabel gpt mkpart
primary ext4 0% 100%` → `mkfs.ext4 /dev/sdb1` → mount → tambahkan baris UUID ke
`/etc/fstab` → `mount -a`.

---

## 4. Langkah 3 — pasang Wazuh (satu perintah)

Versi yang dipakai: **4.14** untuk Ubuntu 26.04 (lihat §0). Untuk Ubuntu 20.04–24.04
versi 4.9 maupun 4.14 sama-sama masuk daftar resmi; `WAZUH_VERSION=4.9` bisa dipakai
bila dosen meminta seri itu.

```bash
sudo apt update && sudo apt install -y curl
cd /root
curl -sSO https://packages.wazuh.com/4.14/wazuh-install.sh
sudo bash ./wazuh-install.sh -a
```

Kalau skrip ada di repo ini:

```bash
sudo bash docs/lab-soc/scripts/10-install-wazuh-aio.sh    # cek prasyarat + install + ringkasan
```

Atau ambil langsung dari GitHub (repo publik, tanpa login) di dalam VM:

```bash
BASE=https://raw.githubusercontent.com/sthyven/SRS-STORE-SIEM/main/docs/lab-soc/scripts
for f in 05-preflight.sh 10-install-wazuh-aio.sh 20-verify-wazuh.sh 30-first-alert-test.sh; do curl -fsSLO "$BASE/$f"; done
sudo bash 05-preflight.sh                # diagnosis; tambahkan --apply --yes bila disk baru sudah ada
sudo bash 10-install-wazuh-aio.sh        # pasang (WAZUH_VERSION bawaannya 4.14)
```

Yang dihasilkan: `wazuh-indexer`, `wazuh-manager`, `wazuh-dashboard`, `filebeat`
terpasang, sertifikat self-signed dibuat, dan kata sandi admin dicetak di akhir
(berkas `wazuh-install-files.tar`).

- Pemeriksaan versi: `10-install-wazuh-aio.sh` mencocokkan rilis OS dengan daftar
  `check_dist` untuk `WAZUH_VERSION` yang dipilih, lalu memberi peringatan bila tidak
  cocok (mis. 4.9 di Ubuntu 26.04). Peringatan itu bukan penghenti, tetapi paket bisa
  gagal dipasang — karena itu bawaannya 4.14.
- Kalau tetap ingin 4.9 di Ubuntu 26.04 dan paket gagal: pindah ke **Ubuntu 24.04 LTS**
  (jalur yang didukung 4.9), jangan memaksa dengan `-i`.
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
| **1A** spesifikasi VM + hostname/IP/disk | `sudo bash 05-preflight.sh` → menulis `/root/js-05-preflight.txt` (hostname, OS, RAM, vCPU, `ip`, `df`, daftar disk, hasil LVM); lengkapi dengan tangkapan layar VMware Settings | `/root/js-05-preflight.txt` |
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
| `sudo vgs` → `command not found` | `vgs` berasal dari paket `lvm2`, yang tidak terpasang bila instalasi tidak memakai LVM (atau dipasang minimal) | cek `lsblk \| grep -i lvm`; bila ada LVM → `sudo apt install -y lvm2` lalu `sudo vgs`/`sudo lvs`; bila tidak ada → normal, pakai disk baru |
| Ubuntu 26.04 diperingatkan installer 4.9 | 26.04 baru masuk daftar `check_dist` pada 4.14 | pasang dengan `WAZUH_VERSION=4.14` (bawaan skrip); 4.9 hanya untuk 20.04–24.04 |
| Indexer cepat penuh | disk sistem 20 GB, dan **disk data 60 GB belum pernah ditambahkan** | tambah disk 60 GB → `05-preflight.sh --apply` atau `lvextend -r` |

---

## 10. Yang tidak bisa dikerjakan tanpa kamu

Semua langkah di atas butuh **login ke dalam VM** (kata sandi `stepen` hanya kamu yang
tahu), dan langkah 5 butuh **hak Administrator Windows** (UAC untuk Virtual Network
Editor). Karena itu run ini berhenti di: skrip siap pakai + diagnosis terverifikasi.
Empat perintah setelah login menuntaskan seluruh lab:

```bash
BASE=https://raw.githubusercontent.com/sthyven/SRS-STORE-SIEM/main/docs/lab-soc/scripts
for f in 05-preflight.sh 10-install-wazuh-aio.sh 20-verify-wazuh.sh 30-first-alert-test.sh; do curl -fsSLO "$BASE/$f"; done
sudo bash 05-preflight.sh --apply --yes   # disk data; tanpa disk baru, pemakaian ini akan berhenti sendiri
sudo bash 10-install-wazuh-aio.sh      # pasang (4.14)
sudo bash 20-verify-wazuh.sh           # bukti 2A
sudo bash 30-first-alert-test.sh 3     # bukti 3
```

Verifikasi yang sudah dijalankan pada run 15 Des 2026 (bukan asumsi):

| Yang diuji | Cara | Hasil |
|---|---|---|
| Sintaks keempat skrip | `bash -n` | lolos |
| Deteksi disk `05-preflight.sh` | `--self-test` (fixture `lsblk -P` + `blkid`) | **6/6 lulus**: disk kosong dipilih, LVM tanpa disk kosong ditolak, disk berisi data ditolak, signature sisa ditolak, root di seluruh disk tidak diusulkan, kandidat terbesar dipilih |
| Penamaan NVMe (`nvme0n1p1`) | fixture terpisah | induk terbaca `nvme0n1`, disk kosong `nvme1n1` terdeteksi |
| Jalan nyata di Linux | Ubuntu 26.04 (WSL), mode periksa | skrip berjalan penuh: OS 26.04 → saran 4.14, gateway/DNS/unduhan OK, tidak mengusulkan disk sistem |
| Gerbang versi installer | blok cek OS dijalankan untuk 4.9 / 4.13 / 4.14 / 4.15 | 4.9 & 4.13 → PERINGATAN, 4.14 & 4.15 → didukung |
| Daftar OS resmi | unduh `wazuh-install.sh` 4.9 & 4.14, baca blok `check_dist` | 4.9 berhenti di 24.04 (baris 980–990); 4.14 memuat 26.04 (baris 1038–1048, daftar di 1051–1057) |
| Logika ekstraksi kata sandi & penyaring alert (run sebelumnya) | berkas tiruan berformat asli Wazuh | lolos |

Referensi:
[1] https://documentation.wazuh.com/4.9/quickstart.html (kebutuhan 4 vCPU / 8 GiB / 50 GB,
daftar OS, perintah `wazuh-install.sh -a`) ·
[2] `wazuh-install.sh` 4.9 dan 4.14 (`check_dist`, `checks_health`, opsi `-i`) ·
[3] konsol `fw-core` dan berkas `vmnetdhcp.conf`, `netmap.conf`, registry `VMnetConfig\vmnet11`.
