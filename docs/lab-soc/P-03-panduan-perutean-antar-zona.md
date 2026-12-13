# P-03 — Perutean Antarzona: Panduan Lengkap fw-core + srv-win

Dokumen kerja untuk praktikum **RKS301 P-03 (Perutean Antarzona dan Domain Windows)**.
Isinya: kondisi lab saat ini, apa yang sudah dikerjakan, dan langkah lengkap yang masih
harus diselesaikan sendiri di GUI OPNsense dan Windows Server.

Acuan nilai: KM-1 (segmentasi + aturan lintas-zona terdokumentasi) dan KM-2 (selisih jam
antar mesin < 2 detik).

---

## 0. Ringkasan kondisi (hasil pemeriksaan 11 Des 2026)

| Hal | Temuan | Arti |
|---|---|---|
| Disk `fw-core.vmdk` (20 GB) | Kosong, tidak ada sistem terpasang | Boot jatuh ke PXE karena tidak ada OS |
| Konfigurasi OPNsense yang pernah dibuat | Hanya di **live mode** (`/` = `/dev/iso9660/OPNSENSE_INSTALL`) | Semua setting hilang setiap reboot — persis keluhan "settingnya hilang" |
| RAM VM | 2 GB | Installer menolak/memperingatkan: butuh ≥ 3 GB untuk menyalin sistem |
| Urutan adapter | `ethernet0..3` = VMnet8, VMnet11, VMnet12, VMnet13 | Cocok dengan rencana zona, tidak perlu ditukar |
| `srv-win` | Punya 3 adapter: VMnet11, VMnet12, VMnet13 | P-03 hanya butuh VMnet12; dua lainnya harus dicabut |
| DHCP VMware | VMnet11/12/13 tanpa adapter host | DHCP bawaan host-only bisa hidup diam-diam — matikan di Virtual Network Editor |

**Akar masalah yang berulang:** OPNsense dijalankan dari ISO (live mode). Di mode itu
sistem membaca dari CD dan menyimpan konfigurasi di RAM. Begitu VM dimatikan, konfigurasi
ikut hilang. Yang benar: login sebagai `installer`, pasang ke disk, lalu **lepaskan CD**
supaya boot berikutnya dari disk.

---

## 1. Yang sudah dikerjakan pada run ini

1. **RAM `fw-core` dinaikkan 2048 → 4096 MB** (`memsize` di `fw-core.vmx`), karena
   installer live-copy butuh ≥ 3000 MB.
2. **OPNsense 26.7 dipasang ke disk** `da0` (20 GB) dengan **ZFS, tipe Stripe**.
   Proses: login `root` → `8) Shell` → `/usr/local/sbin/opnsense-installer` →
   `Install (ZFS)` → `Stripe` → pilih `da0` → `Last Chance: YES`.
3. **CD/DVD diputus** untuk boot berikutnya: `ide1:0.startConnected = "FALSE"`.
   ISO tetap terpasang di setting (tidak dihapus), hanya tidak ikut di-boot.
4. Pemetaan MAC adapter (dipakai untuk memastikan `em0..em3` tidak tertukar):

| Peran | Nama OPNsense | MAC | Segmen |
|---|---|---|---|
| WAN | `em0` | `00:0c:29:73:d8:c1` | VMnet8 (NAT) |
| LAN (SOC) | `em1` | `00:0c:29:73:d8:cb` | VMnet11 — 10.10.11.0/24 |
| OPT1 (Server) | `em2` | `00:0c:29:73:d8:d5` | VMnet12 — 10.10.12.0/24 |
| OPT2 (Klien) | `em3` | `00:0c:29:73:d8:df` | VMnet13 — 10.10.13.0/24 |

Cara memastikan sendiri di console OPNsense: `8) Shell` lalu `ifconfig -a | grep -E "^em|ether"`.
MAC tiap baris `emX` harus sama dengan tabel di atas.

---

## 2. Langkah 1 — Tetapkan peran antarmuka (console)

Setelah reboot dari disk, console menampilkan menu (0–13).

1. Pilih **`1) Assign interfaces`**.
2. `Should VLANs be set up now? [y/n]` → **n**
3. `Enter the WAN interface name` → **em0**
4. `Enter the LAN interface name` → **em1**
5. `Enter the Optional 1 interface name` → **em2**
6. `Enter the Optional 2 interface name` → **em3**
7. `Do you want to proceed? [y/N]` → **y**

Hasil yang benar:

```
WAN  (em0) -> v4/DHCP4: 192.168.84.x/24
LAN  (em1) -> v4: 10.10.11.1/24
OPT1 (em2) -> v4: 10.10.12.1/24
OPT2 (em3) -> v4: 10.10.13.1/24
```

## 3. Langkah 2 — Alamat tiap zona (console `2) Set interface IP address`)

Ulangi untuk LAN, OPT1, dan OPT2. **DHCP server dijawab `n`** untuk ketiganya (P-03:
semua alamat statik), dan web GUI tetap **HTTPS**.

| Antarmuka | IPv4 | Bit | Gateway | IPv6 | DHCP server | GUI |
|---|---|---|---|---|---|---|
| LAN | 10.10.11.1 | 24 | kosong | kosong | **n** | tetap HTTPS |
| OPT1 | 10.10.12.1 | 24 | kosong | kosong | **n** | tetap HTTPS |
| OPT2 | 10.10.13.1 | 24 | kosong | kosong | **n** | tetap HTTPS |

WAN dibiarkan DHCP (`2) Set interface IP address` → WAN → DHCP: **y**), karena VMnet8
punya DHCP VMware.

## 4. Langkah 3 — Akses web GUI

GUI hanya bisa dibuka dari zona yang mengizinkannya (default: LAN). Dari `soc-siem`
(10.10.11.10):

```
https://10.10.11.1
```

Login `root` + password yang dipasang saat instalasi. Kalau sertifikat diperingatkan,
terima (self-signed).

> Jangan buka GUI lewat IP WAN `192.168.84.x` — aturan default memblokir akses GUI dari
> WAN. Kalau perlu darurat, sementara aktifkan di **Firewall > Rules > WAN** sebuah rule
> izin TCP 443 dari `192.168.84.0/24`, lalu hapus lagi setelah selesai.

## 5. Langkah 4 — Matikan DHCP bawaan VMware

**Virtual Network Editor** (butuh *Change Settings* / administrator) → pilih tiap
VMnet11, VMnet12, VMnet13 → hilangkan centang **Use local DHCP service**. Ini penyebab
tersembunyi "dua DHCP hidup bersamaan" yang disebut di modul.

## 6. Langkah 5 — Alamat statik di tiap VM

| VM | Segmen | IP | Gateway | DNS |
|---|---|---|---|---|
| soc-siem | VMnet11 | 10.10.11.10/24 | 10.10.11.1 | 10.10.11.1 (sementara) |
| soc-ir | VMnet11 | 10.10.11.20/24 | 10.10.11.1 | 10.10.11.1 |
| srv-web | VMnet12 | 10.10.12.20/24 | 10.10.12.1 | 10.10.12.21 setelah AD naik |
| srv-win | VMnet12 | 10.10.12.21/24 | 10.10.12.1 | **10.10.12.21** (dirinya sendiri) |
| cli-lnx | VMnet13 | 10.10.13.30/24 | 10.10.13.1 | 10.10.13.1 |
| cli-win / atk-kali | VMnet13 | 10.10.13.31 / .40 | 10.10.13.1 | 10.10.13.1 |

Ubuntu (netplan, `/etc/netplan/*.yaml`):

```yaml
network:
  version: 2
  ethernets:
    ens33:
      dhcp4: false
      addresses: [10.10.11.10/24]
      routes:
        - to: default
          via: 10.10.11.1
      nameservers:
        addresses: [10.10.11.1]
```

```bash
sudo netplan apply && ip -br addr && ip route
```

**Cabut VMnet8 dari semua VM selain fw-core** (VM > Settings > Network Adapter > hapus
atau lepas centang *Connected*). Mesin yang masih punya jalan keluar sendiri membuat
aturan firewall tidak mengikat apa pun.

`srv-win`: sisakan **hanya** adapter VMnet12 (dua lainnya dihapus), lalu set IP
10.10.12.21/24, gateway 10.10.12.1, DNS **10.10.12.21**.

## 7. Langkah 6 — Aturan firewall (inti KM-1)

Prinsip: **tolak secara bawaan, izinkan hanya yang ada di tabel**, dan nyalakan *Log*
pada semua aturan blok supaya buktinya bisa ditarik ke SIEM di Pekan 8.

Alias dulu (**Firewall > Aliases**):

| Nama | Tipe | Isi |
|---|---|---|
| `NET_SOC` | Network | 10.10.11.0/24 |
| `NET_SRV` | Network | 10.10.12.0/24 |
| `NET_CLI` | Network | 10.10.13.0/24 |
| `SIEM` | Host | 10.10.11.10 |

Lalu **Firewall > Rules**. Urutan dari atas ke bawah sangat menentukan.

**Tab LAN (SOC):**
1. Block — source `LAN net`, destination `NET_SRV` — **Log** ✔
2. Block — source `LAN net`, destination `NET_CLI` — **Log** ✔
3. (biarkan rule bawaan *Default allow LAN to any*) → internet tetap jalan

**Tab OPT1 (Server):**
1. Pass — `OPT1 net` → `SIEM`, TCP **1514–1515**
2. Block — `OPT1 net` → `NET_SOC`, **Log** ✔ (menutup port lain ke SIEM)
3. Block — `OPT1 net` → `NET_CLI`, **Log** ✔
4. Pass — `OPT1 net` → any (pemutakhiran paket)

**Tab OPT2 (Klien):**
1. Pass — `OPT2 net` → `SIEM`, TCP **1514–1515**
2. Block — `OPT2 net` → `NET_SOC`, **Log** ✔
3. Pass — `OPT2 net` → `NET_SRV`, TCP **80, 443**
4. Block — `OPT2 net` → `NET_SRV`, **Log** ✔ (menutup port lain ke server)
5. Pass — `OPT2 net` → any

**WAN:** tidak ada rule pass. Rule bawaan **block all** sudah benar (lab tidak
mempublikasikan layanan).

Setiap rule blok: centang **Log**. Cek **Firewall > Log Files > Live View** untuk melihat
trafik tertolak.

## 8. Langkah 7 — NTP (KM-2: selisih < 2 detik)

**Services > Network Time > General**: aktifkan *Enable NTP server*, lalu pilih
interface LAN, OPT1, OPT2 pada *Interfaces* (jangan WAN). Simpan dan **Apply**.

Arahkan seluruh VM ke gateway zonanya sebagai server NTP:

```bash
# Ubuntu/Debian
sudo sed -i 's/^#\?NTP=.*/NTP=10.10.11.1/' /etc/systemd/timesyncd.conf
sudo systemctl restart systemd-timesyncd && timedatectl
```

```powershell
# Windows Server
w32tm /config /manualpeerlist:"10.10.12.1" /syncfromflags:manual /reliable:yes /update
Restart-Service w32time; w32tm /resync
```

Bukti: `chronyc sources -v` atau `w32tm /query /status`, dan `date -u` di dua VM
berbeda — selisih harus di bawah 2 detik.

## 9. Langkah 8 — srv-win: AD DS

1. Pastikan NIC tunggal VMnet12, IP 10.10.12.21/24, **DNS 10.10.12.21**, gateway
   10.10.12.1. Baru setelah itu promosi.
2. `Server Manager > Add Roles and Features > Active Directory Domain Services > Install`.
3. Bendera notifikasi → **Promote this server to a domain controller** →
   **Add a new forest** → nama domain: `lab.local` → password DSRM (catat) → Next sampai
   **Install** → server reboot sendiri.
4. Login sebagai `LAB\Administrator` → **Active Directory Users and Computers** → buat
   OU `Lab` dan satu user biasa, mis. `analis01`.
5. Ubah DNS `srv-web`/`soc-siem` ke `10.10.12.21` bila ingin ikut domain (opsional).

Kesalahan klasik: DNS masih `8.8.8.8` saat promosi → domain lahir cacat.

## 10. Langkah 9 — Matriks uji (wajib: yang lolos **dan** yang tertolak)

Jalankan dari tiap VM, catat hasilnya ke laporan.

| No | Dari | Perintah | Harapan |
|---|---|---|---|
| 1 | cli-lnx | `nc -zv 10.10.11.10 1514` | **berhasil** (klien → SIEM 1514) |
| 2 | srv-web | `nc -zv 10.10.11.10 1515` | **berhasil** (server → SIEM 1515) |
| 3 | cli-lnx | `curl -I http://10.10.12.20` | **HTTP 200/301** (klien → web server) |
| 4 | cli-lnx | `nc -zv 10.10.11.10 22` | **gagal/timeout** (hanya 1514–1515) |
| 5 | soc-siem | `nc -zv 10.10.12.20 80` | **gagal/timeout** (SOC tidak boleh mulai koneksi) |
| 6 | srv-web | `nc -zv 10.10.13.30 80` | **gagal/timeout** (Server → Klien ditolak) |
| 7 | cli-lnx | `ping -c 2 10.10.11.1` | **berhasil** (gateway hidup) |
| 8 | semua | `ping -c 2 8.8.8.8` | **berhasil** (akses WAN) |
| 9 | cli-lnx | `nc -zv 10.10.12.21 3389` | **gagal** (hanya 80/443 ke zona server) |
| 10 | soc-siem | `ping -c 2 10.10.12.21` | **gagal** (ICMP antar zona tertutup) |

Bukti tertolak: buka **Firewall > Log Files > Live View**, saring `block`, screenshot
baris yang menyebut aturan blok dan IP sumber. Baris log inilah yang nanti ditarik ke
Wazuh.

## 11. Bukti untuk laporan P-03

1. Console OPNsense yang menampilkan keempat antarmuka + alamatnya (setelah reboot, bukan
   live mode).
2. **Interfaces > Assignments** (memperlihatkan em0–em3 dan MAC-nya).
3. **Firewall > Rules** tiap tab, dengan kolom *Log* terlihat.
4. **Firewall > Log Files > Live View** saat uji blok.
5. `ip -br addr`/`ipconfig` di 3 VM + `ping` gateway.
6. Screenshot AD DS: domain `lab.local`, user `analis01`.
7. Tabel matriks uji terisi dengan hasil nyata (jangan mengarang hasil).

## 12. Kesalahan yang sudah terbukti menghabiskan waktu

| Gejala | Penyebab | Perbaikan |
|---|---|---|
| Konfigurasi hilang setelah VM dimatikan | Dijalankan dari ISO (live mode) | Pasang ke disk, lepas CD saat boot |
| `host unreachable` dari/ke 10.10.11.10 | Alamat gateway salah (`.1` vs `.10`) | Gateway tiap zona = `10.10.1x.1`; host statik sendiri |
| Installer berhenti / gagal menyalin | RAM 2 GB | Naikkan ke ≥ 3 GB (sekarang 4096 MB) |
| VM dapat IP acak dari VMware | DHCP host-only VMnet11/12/13 masih hidup | Matikan di Virtual Network Editor |
| Promosi AD DS gagal | DNS srv-win belum menunjuk dirinya sendiri | Set DNS 10.10.12.21 sebelum promote |
| Uji "aneh tapi jalan" | Urutan adapter tertukar | Cocokkan MAC tiap `emX` dengan tabel §1 |