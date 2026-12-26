# JS-05 — Instalasi Wazuh all-in-one di VM SIEM (panduan kerja + temuan)

Dokumen kerja untuk **RKS301 JS-05 (Milestone 2: Instalasi SIEM Wazuh)**.
Isinya: kondisi lab yang **sudah saya periksa sendiri** (bukan asumsi), langkah yang
masih harus dikerjakan di dalam VM, cara membuka dashboard dari desktop Windows,
dan pemetaan tiap langkah ke kolom bukti di lembar laporan JS-05.

Pemeriksaan terakhir: **26 Des 2026, 18:20 WIB** (Wazuh 4.14.12 terpasang dan
terverifikasi dari disk + tangkapan layar konsol; lihat §0.4), **25 Des 2026, 17:57 WIB** (vmx `soc-siem` sudah dirapikan dari Windows:
RAM 8192, CD dicopot, suspend basi dipindah; cold boot **terbukti** sampai layar login `stepen` —
netplan masih rusak, jadi Fase 2 belum jalan; lihat §0.3), **22 Des 2026, 18:00 WIB** (kedua VM **di-suspend** 22 Des 01:42–01:43; perbaikan netplan
yang dikirim 00:53 **belum pernah dijalankan** — lihat §0.2), **21 Des 2026, 23:10–23:30 WIB** (sistem terpasang di `soc-siem` **sudah boot dan login**
`stepen`; `fw-core` menyala; RAM VM masih 20572 MB; lihat §0.1), **20 Des 2026, 23:10–23:40 WIB** (1 VM menyala: `soc-siem` dalam sesi live ISO;
disk diperiksa langsung dengan `70-cek-disk-guest.py`), **20 Des 2026, 00:15–00:40 WIB** (Ubuntu
dipasang ulang), **16 Des 2026, 23:50–24:00 WIB** (0 VM menyala; skrip 40 & 55 ditambah
dan diuji), **15 Des 2026, 22:27–22:45 WIB** (0 VM menyala; disk & vmx dibaca dari
berkas) dan **15 Des 2026, 00:20–00:35 WIB** (saat itu 2 VM menyala).

---

## 0.3 Kondisi terbaru (25 Des 2026, 18:05 WIB) — VMware sudah dirapikan; tinggal SATU baris paste

Dikerjakan 25 Des 18:01–18:05 dari Windows (tanpa masuk ke dalam VM):

| Hal | Sekarang | Bukti / cara cek |
|---|---|---|
| **`soc-siem.vmx`** | `memsize = "8192"`; `sata0:0`, `sata0:1` (dua ISO) + `floppy0` **dicopot**; `checkpoint.vmState` dihapus | `soc-siem.vmx`; cadangan `soc-siem.vmx.bak-20261225-1805` |
| **Suspend basi 22 Des** | `.vmss` + `.vmem` (21,5 GB) dipindah ke subfolder `suspend-lama-20261222/` → VMware tidak membacanya (state dianggap mati); 21,5 GB itu boleh dihapus kapan saja | isi folder VM |
| **Cold boot diuji** | `vmrun start` 18:01 → **sampai layar login GDM `stepen`** (bukan live ISO; CD tidak ada) → VM **dibiarkan menyala** | tangkapan konsol VMware 18:03 (`soc-siem - VMware Workstation`, kartu login `stepen`) |
| **`fw-core`** | tetap dalam suspend 22 Des 01:42 (state-nya sah, resume cepat) → **nyalakan ini dulu** | `fw-core.vmx` |
| **netplan** | **masih isi rusak** 238 B, mtime 00:01:03; tak ada `sudo` sejak 22 Des 00:43:26 | `70-cek-disk-guest.py cat /etc/netplan/50-soc-siem.yaml` + mtime inode |
| **Wazuh / /root** | belum ada (`/root` hanya dotfile) | `70-cek-disk-guest.py info`, `ls /root` |

Yang saya ubah hanya berkas VM dari Windows (vmx + memindahkan state suspend) — bukan konsol
di dalam VM. Langkah yang dulu dikerjakan tangan di dialog *Settings* VMware sekarang sudah beres.

**Langkah 1 — di layar login `stepen`: nyalakan `fw-core`, login, lalu paste SATU baris ini** (±25 menit,
satu kali ketik kata sandi sudo; sesudah itu tinggal tunggu):

```bash
echo bmV0d29yazoKICB2ZXJzaW9uOiAyCiAgZXRoZXJuZXRzOgogICAgZW5zMzM6CiAgICAgIHJlbmRlcmVyOiBOZXR3b3JrTWFuYWdlcgogICAgICBkaGNwNDogZmFsc2UKICAgICAgZGhjcDY6IGZhbHNlCiAgICAgIGFkZHJlc3NlczogWzEwLjEwLjExLjEwLzI0XQogICAgICByb3V0ZXM6CiAgICAgICAgLSB0bzogZGVmYXVsdAogICAgICAgICAgdmlhOiAxMC4xMC4xMS4xCiAgICAgIG5hbWVzZXJ2ZXJzOgogICAgICAgIGFkZHJlc3NlczogWzEwLjEwLjExLjEsIDEuMS4xLjFdCg== | base64 -d | sudo tee /etc/netplan/50-soc-siem.yaml >/dev/null && sudo chmod 600 /etc/netplan/50-soc-siem.yaml && sudo netplan apply; i=0; while [ $i -lt 20 ]; do ip -4 route show default | grep -q 10.10.11.1 && break; sleep 1; i=$((i+1)); done; ip -br addr show ens33 && ip -4 route show default && ping -c2 10.10.11.1 && getent hosts packages.wazuh.com && sudo bash -c 'curl -fsSL https://raw.githubusercontent.com/sthyven/SRS-STORE-SIEM/main/docs/lab-soc/scripts/15-jalankan-semua.sh -o /root/15.sh && bash /root/15.sh'
```

Urutan yang terjadi sendiri: tulis netplan (base64, 271 B, sudah diuji `yaml.safe_load` + round-trip) →
`netplan apply` → tunggu rute `10.10.11.1` sampai 20 dtk → cetak `ip`/`ping`/`getent` → unduh
`15-jalankan-semua.sh` → di dalamnya: `05-preflight.sh` → `10-install-wazuh-aio.sh` (15–25 mnt) →
`20-verify-wazuh.sh` → `30-first-alert-test.sh 3` → `25-bukti-offline.sh` → `40-isi-laporan.sh` →
cetak **11 nilai** lembar laporan di akhir (tersimpan juga di `/root/js05/LAPORAN-ISI.txt`, log di `/root/js05/jalankan.log`).

Kalau rantai berhenti sebelum `sudo bash -c …` (paling sering: `ping 10.10.11.1` diam karena `fw-core`
belum menyala, atau `getent` kosong karena DNS Unbound mati): nyalakan/perbaiki `fw-core`, lalu jalankan
sisa Fase 2 tanpa mengulang netplan:

```bash
sudo bash -c 'curl -fsSL https://raw.githubusercontent.com/sthyven/SRS-STORE-SIEM/main/docs/lab-soc/scripts/15-jalankan-semua.sh -o /root/15.sh && bash /root/15.sh'
```

---

## 0.4 Kondisi terbaru (26 Des 2026, 18:20 WIB) — Wazuh 4.14.12 TERPASANG (dibaca dari disk)

Dikerjakan kamu di konsol VM pada 25 Des 23:46 – 26 Des 00:43 WIB; saya verifikasi
ulang dari `soc-siem.vmdk` (tanpa boot) + tangkapan layar konsol 25 Des 23:59.

| Hal | Sekarang | Bukti |
|---|---|---|
| netplan | `50-soc-siem.yaml` **dihapus**; IP diatur `nmcli` → `/etc/netplan/90-NM-14f59568-….yaml` (NetworkManager) | **10.10.11.10/24** di ens33, gateway 10.10.11.1, DNS 1.1.1.1 + 8.8.8.8 |
| Wazuh | **4.14.12-1** — manager, indexer, dashboard (+ filebeat) terpasang; ketiganya **enabled** dan `active` | `dpkg-query -W` (layar 23:59), `/var/lib/dpkg/status`, `multi-user.target.wants` |
| Proses | `wazuh-remoted` (1514), `wazuh-apid`/`python3` (55000), `node` (443 di 0.0.0.0), `java` (9200 **loopback** saja) | `ss -ltnp` (layar 23:59) + berkas pid `/var/ossec/var/run` |
| Alert | **83 alert** pertama, 25 Des 23:32:16 → 26 Des 00:10:57 WIB, semuanya `agent.id 000`, lokasi `journald` | `/var/ossec/logs/alerts/alerts.json` |
| Agen | **belum ada** (`client.keys` kosong) | `/var/ossec/etc/client.keys` |
| Syslog remote | **belum ada** — `<remote>` hanya `secure` 1514/tcp | `/var/ossec/etc/ossec.conf` |
| Jam | zona waktu **Asia/Kuala_Lumpur (+08:00)** = 1 jam lebih maju dari WIB; chrony memakai pool internet | `/etc/timezone`, `/etc/chrony/sources.d/` |
| RAM | `soc-siem` 8192 MB; VM di-**suspend** 26 Des 00:30 (`vmrun list` = 0) | `.vmss` + berkas vmx |

**Sisa JS-05 (untuk laporan Pekan 5):** dua bukti belum ada — **2B** dashboard
terbuka dari host (`https://10.10.11.10`, lihat §6) dan **3** alert uji yang
disengaja (yang ada sekarang alert organik: rootcheck, dpkg, PAM, sudo). Nilai
kolom `[isi]` yang sudah bisa dipakai:

| No | Kolom | Nilai terverifikasi |
|---|---|---|
| 1 | IP aktual | `10.10.11.10/24` di `ens33`, gateway `10.10.11.1`, DNS `1.1.1.1`, `8.8.8.8` |
| 2 | Rilis Ubuntu | Ubuntu **26.04.1 LTS** |
| 3 | Versi paket Wazuh | `4.14.12-1` (manager, indexer, dashboard) |
| 4 | manager | `active (running)`, enabled saat boot |
| 5 | indexer | `active (running)`, enabled saat boot |
| 6 | dashboard | `active (running)`, enabled saat boot |
| 7 | HTTPS dari host analis | **belum diuji** — port 443 mendengarkan di `0.0.0.0`; jalankan §6 |
| 8 | Waktu uji & zona waktu | alert `2026-12-26T00:32:16.815+0800` (25 Des 23:32:16 WIB), VM zona +08:00 |
| 9 | IP sumber / sumber log | `agent.id 000` (manager sendiri), `location: journald` |
| 10 | Timestamp alert | `2026-12-26T00:32:16.815+0800` = 25 Des 2026 23:32:16 WIB |
| 11 | Rule ID | `502` level 3 — *Wazuh server started* (alert pertama); `5402` *Successful sudo to ROOT executed* juga sudah muncul |

**Lanjutan (Pekan 6–7):** checkpoint **M3** — empat sumber log terpusat. Panduannya
di `docs/lab-soc/P-07-panduan-m3-sumber-log.md` (skrip baru
`scripts/80-siapkan-syslog-m3.py` untuk penerima syslog terbatas + rule 100200).

---

## 0.2 Kondisi terbaru (22 Des 2026, 18:00 WIB) — VM di-suspend, perbaikan netplan belum pernah jalan

Diperiksa dari disk `soc-siem.vmdk` (tanpa boot) + berkas VM di folder `Virtual Machines/soc-siem`:

| Hal | Temuan | Bukti / cara cek |
|---|---|---|
| **`soc-siem`** | **di-suspend** 22 Des **01:43**, bukan dimatikan → `soc-siem-a2854060.vmss` + `soc-siem-a2854060.vmem` (21,5 GB) ada; `vmrun list` → **0 VM hidup** | `ls` folder VM (mtime 01:43); `vmware.log` → `Transitioned vmx/execState/val to suspended` |
| **`fw-core`** | ikut **di-suspend** 22 Des **01:42** (`fw-core-c6541e33.vmss`, mem 4096) | folder `fw-core` |
| **`/etc/netplan/50-soc-siem.yaml`** | **masih isi yang rusak**, 238 byte, terakhir ditulis **00:01:03** — baris `version: 2` hilang, `nameserevers`, `via: [10.10.11.1]` (list, harus skalar) | `70-cek-disk-guest.py cat` + jam inode (mtime/ctime 00:01:03, atime 00:01:07) |
| **Perintah setelah itu** | auth.log tamu berhenti di `COMMAND=/usr/sbin/netplan apply` **00:43:26**; **tidak ada** sesi `sudo` lagi sesudahnya (01:21 & 01:41 hanya buka-kunci keyring) | `70-cek-disk-guest.py grep sudo /var/log/auth.log` |
| **`/root`** | hanya dotfile — belum ada `*.sh` / `wazuh-install.sh` → Fase 2 belum mulai | `70-cek-disk-guest.py ls /root` |
| **Wazuh** | **belum ada** (`/var/ossec`, `/etc/wazuh-*` tidak ada) | `70-cek-disk-guest.py info` |
| **RAM / CD** | `memsize` tetap **20572 MB**, kedua ISO masih terpasang | `soc-siem.vmx` |

Kenapa perbaikan belum masuk: perintah 00:43 berbentuk `sudo bash -c 'printf …' > /etc/netplan/…` —
redirection `>` dijalankan **shell user**, jadi gagal *permission denied* sebelum `sudo` jalan; yang
tercatat di auth.log hanya baris `sudo netplan apply` berikutnya. Perbaikan satu-baris yang dikirim
00:53 ("`>` di dalam tanda kutip") **tidak pernah dieksekusi** — tidak ada jejak `sudo` sesudah 00:43:26.

> Catatan jam: jam di log tamu (syslog/auth.log) dan mtime inode **numeriknya sama dengan WIB**
> (tamu menuliskan waktu lokal seolah UTC), jadi tidak perlu dikonversi.

**Langkah 0 — lebih rapi daripada 21 Des (dan tidak ada yang hilang dengan membuang suspend):**

1. `soc-siem` (dan `fw-core`) di VMware → **VM → Power → Power Off** (bukan *Resume*; RAM 20,5 GB di
   host 14,9 GiB bikin host swap). Isi memori suspend tidak menyimpan perbaikan netplan, jadi aman dibuang.
2. `soc-siem` → **VM → Settings**: *Memory* → **8192 MB**; *CD/DVD (SATA)* & *CD/DVD 2 (SATA)* →
   hilangkan centang **Connected** + **Connect at power on**; OK.
3. Nyalakan **`fw-core` dulu** (±60 dtk), baru `soc-siem`, login `stepen`.

**Langkah 1 — tulis netplan tanpa heredoc dan tanpa indentasi (satu baris, wajib copy-paste):**

```bash
echo bmV0d29yazoKICB2ZXJzaW9uOiAyCiAgZXRoZXJuZXRzOgogICAgZW5zMzM6CiAgICAgIHJlbmRlcmVyOiBOZXR3b3JrTWFuYWdlcgogICAgICBkaGNwNDogZmFsc2UKICAgICAgZGhjcDY6IGZhbHNlCiAgICAgIGFkZHJlc3NlczogWzEwLjEwLjExLjEwLzI0XQogICAgICByb3V0ZXM6CiAgICAgICAgLSB0bzogZGVmYXVsdAogICAgICAgICAgdmlhOiAxMC4xMC4xMS4xCiAgICAgIG5hbWVzZXJ2ZXJzOgogICAgICAgIGFkZHJlc3NlczogWzEwLjEwLjExLjEsIDEuMS4xLjFdCg== | base64 -d | sudo tee /etc/netplan/50-soc-siem.yaml >/dev/null && sudo chmod 600 /etc/netplan/50-soc-siem.yaml && sudo netplan apply && sleep 3 && ip -br addr show ens33 && ip -4 route show default && ping -c2 10.10.11.1 && getent hosts packages.wazuh.com && curl -sS -o /dev/null -w '%{http_code}\n' https://packages.wazuh.com
```

Blob itu = YAML di §2 (271 byte, sudah diuji `yaml.safe_load` + round-trip base64) — tidak ada baris
ganda, jadi paste VMware tidak bisa merusak indentasi. `tee` yang di-`sudo` yang menulis berkas (bukan
redirection shell), jadi tidak ada `Permission denied`. Kalau `base64` dianggap tidak ada, pakai
perintah `sudo bash -c 'printf … > /etc/netplan/…'` (dengan `>` **di dalam** kutip) dari §2.

Gate lanjut ke Fase 2: `ens33` = **10.10.11.10/24**, default via **10.10.11.1**, `ping` gateway
menjawab, `getent` mengisi, `curl` = **200/301**. Sesudah itu blok `BASE=…` di §0.1 (unduh skrip →
`05-preflight.sh` → `10-install-wazuh-aio.sh` → `20-verify-wazuh.sh` → `30-first-alert-test.sh 3` →
`25-bukti-offline.sh`).

---

## 0.1 Kondisi 21 Des 2026 (23:10–23:30 WIB) — sistem terpasang SUDAH boot, `fw-core` hidup

| Hal | Temuan | Bukti / cara cek |
|---|---|---|
| **Sistem terpasang** | **boot normal** dan login sebagai `stepen` (desktop GNOME, wizard "Ready to go"); prompt `stepen@stepen-VMware-Virtual-Platform:~$` | tangkapan konsol 21 Des 23:16 & 23:19; `70-cek-disk-guest.py info` → `var/log/wtmp: 384 byte -> ADA login`, `var/log/journal` berisi direktori |
| **`fw-core`** | **menyala**: LAN `em1` **10.10.11.1/24**, OPT1 `em2` 10.10.12.1/24, OPT2 `em3` 10.10.13.1/24, WAN `em0` DHCP **192.168.84.132/24** | konsol OPNsense (`vmrun start` + tab `fw-core`), menu "Enter an option:" |
| **Wazuh** | **belum ada** — `/var/ossec`, `/etc/wazuh-indexer`, `/etc/wazuh-dashboard` tidak ada | `70-cek-disk-guest.py info` |
| **CD/DVD** | **masih terpasang** (`sata0:0` = `autoinst.iso`, `sata0:1` = `ubuntu-26.04.1-desktop-amd64.iso`) → reboot masih bisa mendarat di sesi live ISO | `soc-siem.vmx` |
| **RAM VM** | `memsize = "20572"` MB vs host **14,9 GiB** → turunkan ke **8192 MB** saat VM mati | `soc-siem.vmx` |
| **netplan di sistem terpasang** | hanya dua berkas bawaan: `00-installer-config.yaml` (`ens33`, **tanpa** kunci `renderer`) dan `01-network-manager-all.yaml` (`renderer: NetworkManager`, tanpa `ethernets`). YAML statis **wajib** memuat `renderer: NetworkManager` **di dalam stanza perangkat** — tanpa itu netplan menghasilkan konfigurasi untuk `systemd-networkd` yang tidak berjalan di desktop, dan IP tidak pernah terpasang | `70-cek-disk-guest.py cat etc/netplan/00-installer-config.yaml`; skrip `06-set-static-ip.sh` sudah diperbaiki 21 Des |
| **VMware Tools** | masih **tidak jalan** → `vmrun getGuestIPAddress/captureScreen` ditolak | log VMware |

**Satu blok perintah yang masih harus dijalankan** (dari terminal di desktop `stepen`, saat `fw-core` sudah menyala):

```bash
# 1. IP statis zona SOC — 10.10.11.10/24, gateway & DNS 10.10.11.1
sudo tee /etc/netplan/50-soc-siem.yaml >/dev/null <<'EOF'
network:
  version: 2
  ethernets:
    ens33:
      renderer: NetworkManager
      dhcp4: false
      dhcp6: false
      addresses: [10.10.11.10/24]
      routes:
        - to: default
          via: 10.10.11.1
      nameservers:
        addresses: [10.10.11.1, 1.1.1.1]
EOF
sudo chmod 600 /etc/netplan/50-soc-siem.yaml && sudo netplan apply
sleep 3; ip -br addr show ens33; ip -4 route show default
ping -c2 10.10.11.1; getent hosts packages.wazuh.com          # dua-duanya harus menjawab
```

```bash
# 2. unduh skrip + pasang Wazuh (15–25 menit, ±500 MB)
BASE=https://raw.githubusercontent.com/sthyven/SRS-STORE-SIEM/main/docs/lab-soc/scripts
mkdir -p ~/js05 && cd ~/js05
for f in 05-preflight.sh 10-install-wazuh-aio.sh 20-verify-wazuh.sh 30-first-alert-test.sh 40-isi-laporan.sh; do
  curl -fsSLO "$BASE/$f" || echo "GAGAL: $f"
done
sudo bash 05-preflight.sh
sudo bash 10-install-wazuh-aio.sh
sudo bash 20-verify-wazuh.sh
sudo bash 30-first-alert-test.sh 3
sudo bash 40-isi-laporan.sh; cat /root/js-05-laporan-isi.txt
```

Kalau `ping 10.10.11.1` gagal padahal `fw-core` menyala: cek di konsol OPNsense bahwa `em1` masih
`10.10.11.1/24` dan aturan LAN→WAN mengizinkan keluar. Kalau `getent` gagal tapi ping jalan:
DNS Unbound di `fw-core` mati (pakai `1.1.1.1` sementara sebagai pembanding).

**Sesudah instalasi selesai (jangan lupa, butuh VM mati):**

1. `soc-siem` → Power Off → **VM → Settings**: *CD/DVD (SATA)* dan *CD/DVD 2 (SATA)* → hapus centang
   *Connected* + *Connect at power on*; *Memory* → **8192 MB**; *Options → Advanced* → Firmware tetap BIOS.
2. Nyalakan `fw-core` dulu, baru `soc-siem`. Tanpa pencopotan ISO, reboot berikutnya bisa kembali ke
   sesi live ISO dan pekerjaan di sistem terpasang terlihat "hilang".

---

## 0.1a Kondisi 20 Des 2026 (23:10–23:40 WIB) — Ubuntu SUDAH terpasang, tetapi VM boot dari ISO

Pemeriksaan pakai `70-cek-disk-guest.py` (membaca VMDK dari Windows, tanpa VMware Tools) + tangkapan konsol.

| Hal | Temuan | Bukti / cara cek |
|---|---|---|
| **Ubuntu di disk `soc-siem`** | **SUDAH terpasang**: Ubuntu 26.04.1 LTS, hostname `stepen-VMware-Virtual-Platform`, satu-satunya user `stepen` (uid 1000), zona waktu Asia/Kuala_Lumpur, root ext4 60 GiB, GRUB terpasang (`bios_grub` sda1 + `/boot/grub/grub.cfg`), kernel `7.0.0-30-generic` | `python 70-cek-disk-guest.py info`; `var/log/installer/subiquity-server-info.log` berakhir `ApplicationState.DONE` |
| **Sistem terpasang belum pernah di-boot** | `/var/log/wtmp` 0 byte, `/var/log/journal` kosong, `/home/stepen` hanya `.bashrc/.profile/.bash_logout`, `AccountsService/users` kosong | `70-cek-disk-guest.py info` + `ls` |
| **VM yang menyala sekarang = sesi LIVE ISO**, bukan sistem terpasang | prompt `ubuntu@ubuntu: ~`, hostname `ubuntu`, desktop kosong tanpa ikon installer | tangkapan konsol 20 Des 23:12 & 23:26 |
| Penyebabnya | **CD/DVD masih terpasang ISO** `ubuntu-26.04.1-desktop-amd64.iso` (`sata0:1`) + `autoinst.iso` (`sata0:0`) dan `floppy0` → BIOS boot dari CD | `soc-siem.vmx`; log VMware memuat `sata0:1.fileName = …ubuntu-26.04.1-desktop-amd64.iso` |
| Akibatnya | semua yang diketik di sesi live (termasuk `sudo nano /etc/netplan/01-network-manager-all.yaml` yang terlihat di konsol 23:26) **hilang saat reboot**; `06-set-static-ip.sh` menolak jalan di sesi live (`/rofs` ada) | skrip 06 blok “0. live session” |
| **Wazuh** | **belum ada**: `/var/ossec`, `/etc/wazuh-indexer`, `/etc/wazuh-dashboard` tidak ada; tidak ada paket `wazuh*` di `var/lib/dpkg/status` | `70-cek-disk-guest.py info` |
| RAM `soc-siem` | **20.572 MB** vs RAM host **14,9 GiB (bebas ±1,0 GiB, beban 93 %)** → host swap terus | `memsize` di `soc-siem.vmx`; `probe_host_ram.py` |
| `fw-core` | **mati**; hanya `soc-siem` yang menyala (kunci `fw-core.vmx.lck` basi, bukan VM hidup) | `vmrun list` |
| VMware Tools | tetap **tidak jalan** → `vmrun getGuestIPAddress/captureScreen` ditolak | log VMware `VIX_E_TOOLS_NOT_RUNNING` |

**Tiga hal yang harus dibetulkan sebelum instalasi Wazuh (urutan penting):**

1. Matikan `soc-siem`, lalu **VM → Settings → CD/DVD (SATA): hapus centang Connected + Connect at power on**; lakukan juga untuk **CD/DVD 2 (SATA)** (`autoinst.iso`). Kalau ISO dibiarkan terpasang, VM akan terus boot ke sesi live dan semua kerja hilang.
2. Di jendela Settings yang sama: **Memory → 8192 MB**.
3. Nyalakan **`fw-core` lebih dulu** (± 60 detik sampai menu OPNsense muncul), baru `soc-siem`. Tanpa `fw-core` gateway 10.10.11.1 tidak ada → `apt`, `getent`, `curl` mustahil jalan.

Setelah boot benar, prompt menjadi **`stepen@stepen-VMware-Virtual-Platform`** (bukan `ubuntu@ubuntu`).
Cara cepat memastikan sesi yang sedang jalan: `cat /etc/hostname` → `stepen-VMware-Virtual-Platform` = sistem terpasang; `ubuntu` = sesi live ISO.

> Sebelumnya (20 Des 00:40) kondisi ini belum diketahui karena VMware Tools mati dan satu-satunya sumber
> adalah tangkapan konsol; `70-cek-disk-guest.py` sekarang menjawabnya langsung dari disk.

**Cara cek disk dari Windows tanpa boot (alat baru `70-cek-disk-guest.py`, hanya membaca):**

```bash
cd C:/Users/User/Documents/web_app/docs/lab-soc/scripts
uv run --no-project --python 3.13 python 70-cek-disk-guest.py info
uv run --no-project --python 3.13 python 70-cek-disk-guest.py ls  /etc/netplan
uv run --no-project --python 3.13 python 70-cek-disk-guest.py cat /etc/hostname
```

Keluarannya: hostname, rilis, daftar user, ada/tidak `/var/ossec`, apakah `wtmp` sudah berisi
(pernah login), dan apakah ada penanda sesi live. Skrip membaca VMDK sparse + GPT + ext4
langsung, jadi tidak peduli VMware Tools mati.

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
| VM `siem` (baru) | 4 vCPU, **20 GiB RAM**, **1 disk 20 GB** (≈21 GB), adapter VMnet11, dibuat 13 Des 22:28 lewat Easy Install Ubuntu 26.04, akun yang dibuat saat instalasi | `siem.vmx`, `siem.vmdk` (`8323072×5 + 327680` sektor) |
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

> **Per 19–20 Des 2026** `soc-siem` sudah dipasang ulang Ubuntu 26.04 dengan **satu disk
> 60 GiB**, jadi masalah "disk data belum ada" hilang. Dua hal yang masih harus
> dibetulkan sebelum instalasi: turunkan RAM `soc-siem` **20.572 → 8.192 MB** (VM harus
> dimatikan dulu) dan **nyalakan `fw-core`** (§0.1).

> Catatan RAM: host hanya punya 14,9 GiB. Memberi 20 GiB ke satu VM membuat host
> memindahkan halaman memori VM ke disk terus-menerus. 8 GiB (sesuai spesifikasi
> Wazuh untuk 1–25 agen) sudah lebih dari cukup.

---

## 2.0 Urutan dari nol — Ubuntu baru, sekali jalan

Dipakai setelah Ubuntu **dipasang ulang** (kondisi sekarang, §0.1). Perkiraan total
60–90 menit; unduhan Wazuh ± 500 MB, installer ± 15–25 menit.

**Langkah 0 — di Windows, sebelum menyentuh guest**

1. `soc-siem` → **VM → Power → Shut Down Guest** (kalau yang tampil `ubuntu@ubuntu`, itu sesi live —
   tidak ada yang perlu disimpan). Jangan *Suspend*: perubahan RAM tidak bisa dilakukan saat VM hidup.
2. **VM → Settings → Memory → 8192 MB → OK.** (Sekarang 20.572 MB, sedangkan RAM host
   15,67 GB → guest dipaksa swap, konsol terasa membeku.)
3. Masih di Settings: **CD/DVD (SATA) → hilangkan centang *Connected* dan *Connect at power on***;
   ulangi untuk **CD/DVD 2 (SATA)** (`autoinst.iso`). Ini yang membuat VM selalu kembali ke sesi
   live ISO: selama ISO `ubuntu-26.04.1-desktop-amd64.iso` terpasang, BIOS boot dari CD.
4. Nyalakan **`fw-core` lebih dulu**, tunggu ± 60 detik sampai menu OPNsense muncul.
   Tanpa ini gateway 10.10.11.1 tidak ada dan guest akan terus menampilkan
   *“Activation of network connection failed”*.
5. Nyalakan **`soc-siem`**. Kalau CD sudah dilepas, yang muncul adalah **layar login Ubuntu
   dengan user `stepen`** (hostname `stepen-VMware-Virtual-Platform`), bukan desktop live.
   Masuk dengan kata sandi yang kamu buat saat instalasi.

**Langkah 1 — IP statis di guest** (rincian & triase di §2): `sudo bash 06-set-static-ip.sh`
menulis netplan untuk antarmuka yang benar lalu memverifikasi. `ip -br addr` harus
menunjukkan `10.10.11.10/24`, `ip -4 route show default` harus lewat `10.10.11.1`.
Karena jaringan belum jalan, skrip belum bisa diunduh — tulis netplan dulu dengan blok ini:

```bash
sudo tee /etc/netplan/50-soc-siem.yaml >/dev/null <<'EOF'
network:
  version: 2
  ethernets:
    ens33:
      dhcp4: false
      dhcp6: false
      addresses: [10.10.11.10/24]
      routes:
        - to: default
          via: 10.10.11.1
      nameservers:
        addresses: [10.10.11.1]
EOF
sudo chmod 600 /etc/netplan/50-soc-siem.yaml
sudo netplan apply
ip -br addr show ens33        # harus 10.10.11.10/24
```

**Langkah 2 — internet, bukan hanya IP** (ini yang paling sering terlewat):

```bash
ping -c2 10.10.11.1                                            # gateway hidup?
getent hosts packages.wazuh.com                                # DNS jalan?
curl -sS -o /dev/null -w '%{http_code}\n' https://packages.wazuh.com   # 200/301 = siap
```

`000`, `Could not resolve host`, atau timeout = WAN `fw-core` belum meneruskan. Perbaiki
itu dulu (Interfaces → WAN harus dapat DHCP dari VMnet8, lalu Firewall → NAT → outbound
interface WAN). **Jangan** lanjut ke instalasi selama angka ini bukan 200/301.

**Langkah 3 — ambil skrip** (satu blok, dari dalam VM):

```bash
BASE=https://raw.githubusercontent.com/sthyven/SRS-STORE-SIEM/main/docs/lab-soc/scripts
for f in 06-set-static-ip.sh 05-preflight.sh 10-install-wazuh-aio.sh 20-verify-wazuh.sh 25-bukti-offline.sh 30-first-alert-test.sh 40-isi-laporan.sh; do
  curl -fsSLO "$BASE/$f" || echo "GAGAL: $f"
done
ls -l *.sh      # harus ada 7 berkas, bukan 0 byte
```

Kalau `curl` gagal: tempel lewat clipboard (§2, bagian *Kalau unduhan di VM gagal*).

**Langkah 4 — ruang disk** (dengan disk 60 GiB sekarang biasanya langsung lolos):

```bash
df -h / ; sudo bash 05-preflight.sh          # mode periksa, tidak menulis apa pun
```

Skrip menjawab “ruang siap (… GB) — lanjut” bila bebas ≥ 40 GB. Karena root sudah 60 GiB,
`--apply` (format disk baru) **tidak diperlukan** kecuali kamu memang menambah disk kedua.

**Langkah 5 — pasang Wazuh 4.14**

```bash
sudo bash 10-install-wazuh-aio.sh            # WAZUH_VERSION=4.14 (Ubuntu 26.04)
```

Kata sandi admin dicetak di akhir dan disimpan di `/root/wazuh-install-files.tar` —
**jangan** difoto bersama kata sandi terlihat (Bukti 1B harus disensor).
Kalau terputus: `sudo bash ./wazuh-install.sh -u` lalu ulangi sekali.

**Langkah 6 — verifikasi & alert pertama** (Bukti 2A dan 3)

```bash
sudo bash 20-verify-wazuh.sh                 # -> /root/js-05-evidence.txt
sudo bash 30-first-alert-test.sh 3           # 3 percobaan sudo gagal -> /root/js-05-alert-test.txt
```

**Langkah 7 — nilai 11 kolom laporan**

```bash
sudo bash 25-bukti-offline.sh                # -> /root/js-05-laporan-isi.txt (11 baris)
```

Salin berkas itu ke Windows (clipboard/shared folder, mis. ke `C:/Users/User/Downloads/`),
lalu di Git Bash:

```bash
cd C:/Users/User/Documents/web_app/docs/lab-soc/scripts
uv run --no-project --python 3.13 --with python-docx python 60-isi-docx.py \
  "C:/Users/User/Documents/soc/J4/JS-05 Milestone 2 Wazuh - Draf.docx" \
  "C:/Users/User/Downloads/js-05-laporan-isi.txt" --hapus-catatan
```

Keluaran: `… - Draf - Terisi.docx` di folder yang sama (draf asli tidak ditimpa).
Argumennya **posisional** (`docx` lalu `data`); tambahkan `--dry-run` untuk melihat
pemetaan sebelum menulis, dan `--isi 7 "…"` untuk menimpa satu nomor.

Nomor 7 (akses dashboard dari host) diisi dari Windows:
`bash 55-check-host-access.sh` — hasilnya bisa ditimpa dengan `--isi 7 "…"`.

---

## 2. Langkah 1 — beri IP statis 10.10.11.10/24

Login ke console VM di VMware, buka terminal.

> **25 Des:** jalur tercepat sekarang ada di **§0.3** — satu baris paste yang menulis netplan benar
> (base64), menerapkan, memeriksa gate, lalu menjalankan `15-jalankan-semua.sh` (seluruh Fase 2).
> Bagian di bawah tetap berlaku kalau ingin menulis YAML dengan tangan atau memakai `06-set-static-ip.sh`.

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

### Kalau yang muncul `netplan-ens33:` dan `nmcli con mod` ditolak

Di Ubuntu hasil instalasi baru, `nmcli -t -f NAME,DEVICE con show` sering hanya
menampilkan `lo:lo` dan **`netplan-ens33:`** (kolom DEVICE kosong). Nama itu dibuat
otomatis oleh netplan, dan `nmcli` bisa menolak mengubahnya:

- `Error: unknown connection 'Wired connection 1'` → nama itu **tidak ada** di mesin ini;
  jangan pakai contoh dari internet, pakai keluaran `con show`.
- `Error: invalid <setting>.<property> 'ipv4'` → argumen `nmcli` terpotong (baris baru
  setelah `ipv4`, atau tanda kutip tidak menutup). Satu baris utuh, tanpa backslash.
- `Error: unknown connection 'ens33'` / `'netplan'` → itu nama **perangkat**, bukan nama
  koneksi; yang benar `netplan-ens33`.

Paling andal di mesin ber-netplan: ubah berkas netplan-nya, bukan lewat `nmcli`.

```bash
ls /etc/netplan/                       # mis. 00-installer-config.yaml + 01-network-manager-all.yaml
sudo nano /etc/netplan/50-cloud-init.yaml   # atau berkas baru: 50-soc-siem.yaml
```

```yaml
network:
  version: 2
  ethernets:
    ens33:
      renderer: NetworkManager        # WAJIB di Ubuntu Desktop (lihat catatan di bawah)
      dhcp4: false
      dhcp6: false
      addresses: [10.10.11.10/24]
      routes:
        - to: default
          via: 10.10.11.1
      nameservers:
        addresses: [10.10.11.1, 1.1.1.1]
```

**Kenapa `renderer: NetworkManager` wajib (temuan 21 Des 2026):** di sistem hasil instalasi
Ubuntu Desktop ada dua berkas bawaan — `00-installer-config.yaml` mendefinisikan `ens33`
**tanpa** kunci `renderer`, dan `01-network-manager-all.yaml` hanya menulis
`renderer: NetworkManager` tanpa `ethernets`. Kalau berkas statis baru tidak menyebut renderer
per perangkat, netplan menyiapkan konfigurasi untuk **`systemd-networkd`** yang tidak berjalan di
desktop: `netplan apply` bilang sukses, `ip -br addr` tetap kosong (gejalanya sama dengan
"Activation of network connection failed" di pojok kanan atas).

```bash
sudo chmod 600 /etc/netplan/*.yaml     # netplan menolak berkas yang world-readable
sudo netplan apply
```

Perhatikan dua salah ketik yang mudah terjadi dan sudah pernah muncul di sesi ini:
alamatnya **10.10.11.10** (bukan `10.10.10.11`), gateway **10.10.11.1**, dan
alamat + prefix **/24** ikut ditulis.

**Menulis berkas ini tanpa editor (paling tahan salah) — dipakai sejak 22 Des.** Paste ke konsol VMware
mengacak indentasi dan pernah mengubah `via: 10.10.11.1` menjadi `via: [10.10.11.1]`; heredoc juga
pernah kehilangan baris. Cara di bawah hanya **satu baris** tanpa kutip: isi YAML (271 byte, sama
persis dengan blok di atas) di-`base64`, lalu `tee` yang di-`sudo` yang menulis berkas:

```bash
echo bmV0d29yazoKICB2ZXJzaW9uOiAyCiAgZXRoZXJuZXRzOgogICAgZW5zMzM6CiAgICAgIHJlbmRlcmVyOiBOZXR3b3JrTWFuYWdlcgogICAgICBkaGNwNDogZmFsc2UKICAgICAgZGhjcDY6IGZhbHNlCiAgICAgIGFkZHJlc3NlczogWzEwLjEwLjExLjEwLzI0XQogICAgICByb3V0ZXM6CiAgICAgICAgLSB0bzogZGVmYXVsdAogICAgICAgICAgdmlhOiAxMC4xMC4xMS4xCiAgICAgIG5hbWVzZXJ2ZXJzOgogICAgICAgIGFkZHJlc3NlczogWzEwLjEwLjExLjEsIDEuMS4xLjFdCg== | base64 -d | sudo tee /etc/netplan/50-soc-siem.yaml >/dev/null && sudo chmod 600 /etc/netplan/50-soc-siem.yaml && sudo netplan apply && sleep 3 && ip -br addr show ens33 && ip -4 route show default && ping -c2 10.10.11.1 && getent hosts packages.wazuh.com && curl -sS -o /dev/null -w '%{http_code}\n' https://packages.wazuh.com
```

Bila ingin memeriksa isinya dulu: `sudo cat /etc/netplan/50-soc-siem.yaml` (harus ada `version: 2`,
`renderer: NetworkManager`, `via: 10.10.11.1` **tanpa** kurung siku, `nameservers` betul).
Jangan menulis `sudo … > /etc/netplan/…` — `>` dijalankan shell user biasa dan langsung
`Permission denied`; redirection harus di dalam `sudo bash -c '… > …'` (kalau memakai cara lama).

**Kalau prompt-nya `ubuntu@ubuntu`** (bukan nama pengguna kamu), berarti masih **sesi
live installer**, bukan sistem yang sudah terpasang — apa pun yang diubah di sini hilang
setelah reboot. Cek lalu selesaikan instalasi dulu:

```bash
[ -d /rofs ] && echo "SESI LIVE — belum terpasang"; lsblk -o NAME,SIZE,MOUNTPOINTS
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

### Kalau unduhan di VM gagal → `No such file or directory`

Gejala: `sudo bash 20-verify-wazuh.sh` menjawab `bash: 20-verify-wazuh.sh: No such file
or directory` padahal perintah `curl` di atasnya "diam saja". Sebabnya: `curl -sO` yang
gagal **tidak menulis berkas** dan `-s` menyembunyikan pesan galatnya. Paling sering
akarnya VM tidak punya rute internet setelah IP dibuat statis (gateway `10.10.11.1` /
OPNsense belum meneruskan ke WAN, atau DNS belum jalan). Bedakan dengan tiga perintah
ini **di dalam VM**:

```bash
ip -4 route show default                                                  # ada "default via 10.10.11.1"?
getent hosts raw.githubusercontent.com                                    # keluar IP, atau kosong?
curl -sS -o /dev/null -w '%{http_code}\n' https://raw.githubusercontent.com   # 200/301 = internet hidup
```

`Could not resolve host`, `Network is unreachable`, atau `000` = unduhan di VM memang
tidak mungkin. **Lab tetap bisa diselesaikan** karena semua bukti bisa diambil tanpa
internet — tempel isi skrip lewat clipboard:

1. Di Windows (yang punya internet) buka halaman raw skripnya, mis.
   `https://raw.githubusercontent.com/sthyven/SRS-STORE-SIEM/main/docs/lab-soc/scripts/25-bukti-offline.sh`
2. **Ctrl+A** lalu **Ctrl+C**.
3. Di terminal VM:

```bash
cat > /root/25.sh <<'EOF'
# paste di sini (klik kanan atau Ctrl+Shift+V), Enter, lalu ketik EOF dan Enter
EOF
sudo bash /root/25.sh
```

Cara yang sama berlaku untuk skrip lain (`20-verify-wazuh.sh`, `30-first-alert-test.sh`,
`40-isi-laporan.sh`) — cukup ganti nama berkasnya. Kalau clipboard VMware tidak
nyambung: VM → Settings → Options → Guest Isolation → centang *Enable copy and paste*,
atau pakai Shared Folders, atau ketik ulang perintah manual di §5 dan §7 (hanya
beberapa baris).

`25-bukti-offline.sh` mencetak nilai untuk **11 kolom `[isi]`** sekaligus status
daemon/port, tanpa mengunduh apa pun. Internet hanya dibutuhkan lagi bila Wazuh
**belum** terpasang (`apt`, installer) — untuk itu perbaiki dulu rute WAN `fw-core`.

---

## 3. Langkah 2 — cek/ tambah ruang disk (termasuk kasus `vgs: command not found`)

Wazuh all-in-one menulis data indexer ke `/var/lib/wazuh-indexer`. Rekomendasi resmi
**50 GB** untuk retensi 90 hari; disk 20 GB hanya cukup untuk lab sangat kecil.

Ringkasan situasi di mesin ini (diperiksa **20 Des 2026**): `soc-siem` kini punya **satu
disk 60 GiB** hasil pemasangan ulang 19 Des, jadi `/var/lib/wazuh-indexer` mendapat ruang
dari root itu (bebas ± 55 GB setelah Ubuntu terpasang) dan **disk data tambahan tidak
wajib**. VM `siem` (20 GiB) sudah tidak dipakai — foldernya hanya menyisakan `_flp_dump`.

Bila suatu saat disk hanya 20 GiB lagi, ruang data harus diambil dari salah satu:
(a) menambah disk 60 GB di VMware, atau (b) memperluas LVM bila instalasi memakai LVM.
Keduanya dikerjakan otomatis oleh `05-preflight.sh` (lihat bawah) — tetapi hanya kalau
disknya memang sudah ditambahkan atau ruang LVM-nya ada.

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
for f in 05-preflight.sh 10-install-wazuh-aio.sh 20-verify-wazuh.sh 30-first-alert-test.sh 40-isi-laporan.sh; do curl -fsSLO "$BASE/$f"; done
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

### Cek cepat dari Windows (Bukti 2B)

Setelah Cara A atau B, jalankan di **Git Bash** (bukan di dalam VM):

```bash
bash 55-check-host-access.sh              # atau: SIEM_IP=10.10.11.10 bash 55-check-host-access.sh
```

Skrip hanya membaca: adapter VMnet11, rute `10.10.11.0/24`, ping gateway, koneksi 443,
dan kode HTTPS + judul halaman. Empat baris `OK` berarti jalur host → dashboard siap;
kode `000` berarti belum ada jalur, `502/503` berarti dashboard belum siap.
Baris terakhirnya langsung memberi kalimat yang dipakai untuk kolom `[isi]` nomor 7.
Skrip ini **tidak** butuh Administrator dan tidak mengubah konfigurasi apa pun.

> Kondisi 16 Des 2026 23:57 (dijalankan di host ini): 4 masalah — adapter VMnet11 tidak
> ada, tidak ada rute, gateway tidak menjawab, 443 timeout. Artinya jalur desktop → SIEM
> memang belum ada dan harus dibuat lewat Cara A/B di atas.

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

### 8.1 Sebelas kolom `[isi]` dan pengisinya

Draf docx punya **11 kolom bertanda `[isi]`**. Satu perintah di VM mencetak 10 di
antaranya, bernomor sama dengan tabel ini:

```bash
sudo bash 40-isi-laporan.sh          # menulis /root/js-05-laporan-isi.txt
```

Kalau VM tidak punya internet (skrip tidak bisa diunduh), pakai varian tanpa unduhan:
`sudo bash 25-bukti-offline.sh` — mencetak 11 nilai yang sama ke berkas yang sama
(cara menempelkannya di §2).

Setelah 11 nilai ada di berkas teks, pengisian dokumen bisa otomatis (tanpa klik satu
per satu di Word) — jalankan di Git Bash Windows:

```bash
uv run --no-project --python 3.13 --with python-docx python 60-isi-docx.py \
  "C:/Users/User/Documents/soc/J4/JS-05 Milestone 2 Wazuh - Draf.docx" "C:/Users/User/Downloads/js-05-laporan-isi.txt" \
  --hapus-catatan
```

Keluaran: `… - Draf - Terisi.docx` (draf asli tidak ditimpa). Skrip mengganti
`[isi #1]`…`[isi #11]`, mempertahankan format run aslinya, dan melaporkan sisa penanda.
Nilai nomor 7 bisa ditimpa langsung: `--isi 7 "HTTP 200 dari 10.10.11.50, judul halaman …"`.

Dua kalimat di draf **bukan penanda** dan harus diubah manual: (a) paragraf status
“Status draf … tidak ada VM VMware yang berjalan …” (hilang dengan `--hapus-catatan`),
dan (b) “satu disk sistem 20 GiB (disk data 60 GiB belum ditambahkan saat draf ini
dibuat)” — sekarang **satu disk 60 GiB**, jadi ganti dengan “satu disk 60 GiB”.

| No | Kolom di draf | Sumber nilai |
|---|---|---|
| 1 | Penjelasan 1A — IP aktual | `40-isi-laporan.sh` baris 1 (IP + antarmuka + gateway) |
| 2 | Penjelasan 1A — Rilis Ubuntu | baris 2 (PRETTY_NAME + kernel) |
| 3 | Penjelasan 1A — Versi paket Wazuh | baris 3 (versi manager/indexer/dashboard) |
| 4 | Penjelasan 2A — manager | baris 4 (`is-active` + `is-enabled`) |
| 5 | Penjelasan 2A — indexer | baris 5 |
| 6 | Penjelasan 2A — dashboard | baris 6 |
| 7 | Penjelasan 2A — akses HTTPS dari host analis | **dari Windows**: `55-check-host-access.sh` poin 4 |
| 8 | Penjelasan 3 — waktu uji & zona waktu | baris 8 (dibaca dari `/root/js-05-alert-test.txt`) |
| 9 | Penjelasan 3 — IP sumber / sumber log | baris 9 (agent.id 000 + lokasi log) |
| 10 | Penjelasan 3 — timestamp alert | baris 10 (alert agent 000 terakhir) |
| 11 | Penjelasan 3 — rule ID | baris 11 (rule id + level + deskripsi) |

Bila baris 8–11 kosong, `30-first-alert-test.sh` belum dijalankan — jalankan dulu,
lalu ulangi `40-isi-laporan.sh`. Nomor 7 tidak akan pernah terisi dari dalam VM:
akses dari host memang jalur yang berbeda (lihat §6).

---

## 9. Kendala yang sudah terbukti + penyelesaian

| Gejala | Penyebab terverifikasi | Tindakan |
|---|---|---|
| Prompt `ubuntu@ubuntu`, `/etc/netplan` yang diedit hilang setelah reboot | VM **boot dari ISO** karena CD/DVD masih terpasang; sistem terpasang di disk (`stepen`) tidak pernah di-boot | matikan VM → Settings → CD/DVD (SATA) + CD/DVD 2 (SATA): hilangkan *Connected* & *Connect at power on* → nyalakan → login `stepen` |
| Konsol Ubuntu sangat lambat / seolah mati | VM diberi 20 GiB RAM, host hanya 14,9 GiB (bebas 0,9 GiB) | matikan VM, turunkan RAM ke 8192 MB, nyalakan lagi |
| VM tidak punya IP, `apt update` gagal | VMnet11 tanpa DHCP dan guest mengharap DHCP | IP statis 10.10.11.10/24 (langkah 1) |
| Dashboard tidak bisa dibuka dari desktop | host tanpa adapter VMnet11 (`UseAdapter = 0`) | cara A/B (langkah 5) |
| Web GUI OPNsense tidak terbuka dari host | akses WAN 443 tertutup (uji: timeout) | kelola dari konsol VMware |
| “Settingan fw-core hilang” (keluhan lama) | dulu OPNsense jalan dari ISO (live mode) | **sudah beres**: sekarang boot dari disk, IP LAN/OPT tampil di konsol |
| Installer berhenti soal hardware | RAM `< 3,7 GiB` atau core `< 2` | penuhi RAM ≥ 4 GiB, atau `-i` |
| `sudo vgs` → `command not found` | `vgs` berasal dari paket `lvm2`, yang tidak terpasang bila instalasi tidak memakai LVM (atau dipasang minimal) | cek `lsblk \| grep -i lvm`; bila ada LVM → `sudo apt install -y lvm2` lalu `sudo vgs`/`sudo lvs`; bila tidak ada → normal, pakai disk baru |
| Ubuntu 26.04 diperingatkan installer 4.9 | 26.04 baru masuk daftar `check_dist` pada 4.14 | pasang dengan `WAZUH_VERSION=4.14` (bawaan skrip); 4.9 hanya untuk 20.04–24.04 |
| Indexer cepat penuh | disk sistem 20 GB, dan **disk data 60 GB belum pernah ditambahkan** | tambah disk 60 GB → `05-preflight.sh --apply` atau `lvextend -r` |
| `sudo bash 20-verify-wazuh.sh` → `No such file or directory` | `curl -sO` gagal tanpa suara (VM tanpa rute internet/DNS setelah IP statis), jadi tidak ada berkas yang dijalankan | cek `ip -4 route show default` + `getent hosts raw.githubusercontent.com`; bila kosong, tempel skrip lewat clipboard dan jalankan `25-bukti-offline.sh` (§2) |

---

## 10. Yang tidak bisa dikerjakan tanpa kamu

**Status 22 Des 18:00:** kedua VM **di-suspend** (01:42–01:43) dan perbaikan netplan yang dikirim 00:53
**belum pernah dijalankan** (auth.log tamu berhenti di `sudo netplan apply` 00:43:26; berkas
`50-soc-siem.yaml` masih 238 byte isi rusak dari 00:01:03). Tidak ada yang perlu diselamatkan dari
memori suspend → **Power Off**, turunkan RAM ke 8192 MB + lepas kedua CD/DVD, nyalakan `fw-core` lalu
`soc-siem`, lalu tempel **satu baris base64** di §0.2. Semua langkah sisanya (unduh skrip → preflight →
instal Wazuh → verifikasi → alert → 11 nilai laporan) ada di §0.1.

**Status 21 Des 23:30:** login ke VM **sudah berhasil** (desktop `stepen`, `wtmp` 384 byte) dan
`fw-core` menyala — jadi blok di bawah tinggal dijalankan dari terminal di desktop VM. Yang tetap
tidak bisa dikerjakan dari sini hanya pekerjaan **di dalam** sesi GUI/terminal itu sendiri
(kata sandi `sudo` hanya kamu yang tahu).

Semua langkah di atas butuh **login ke dalam VM** (kata sandi VM hanya kamu yang
tahu; jangan pernah menaruhnya di repo publik), dan langkah 5 butuh **hak Administrator Windows** (UAC untuk Virtual Network
Editor). Karena itu run ini berhenti di: skrip siap pakai + diagnosis terverifikasi.
Urutan perintah setelah login ada di **§2.0** — ringkasnya:

```bash
BASE=https://raw.githubusercontent.com/sthyven/SRS-STORE-SIEM/main/docs/lab-soc/scripts
for f in 06-set-static-ip.sh 05-preflight.sh 10-install-wazuh-aio.sh 20-verify-wazuh.sh 25-bukti-offline.sh 30-first-alert-test.sh 40-isi-laporan.sh 55-check-host-access.sh; do curl -fsSLO "$BASE/$f"; done
sudo bash 06-set-static-ip.sh          # IP statis 10.10.11.10/24 lewat netplan (idempoten)
sudo bash 05-preflight.sh              # periksa ruang (dengan disk 60 GiB: langsung "ruang siap")
sudo bash 10-install-wazuh-aio.sh      # pasang (4.14)
sudo bash 20-verify-wazuh.sh           # bukti 2A
sudo bash 30-first-alert-test.sh 3     # bukti 3
sudo bash 25-bukti-offline.sh          # 11 nilai kolom [isi] (dipakai 60-isi-docx.py)
```

Lalu di **Git Bash Windows** (setelah §6 Cara A/B): `bash 55-check-host-access.sh` —
memberi nilai kolom `[isi]` nomor 7. Isi draf docx mengikuti tabel §8.1.

Bila `curl` di VM gagal (`No such file or directory`): tempel skripnya lewat clipboard
(§2), lalu jalankan `sudo bash 25-bukti-offline.sh` — satu skrip tanpa unduhan yang
langsung mencetak 11 nilai kolom `[isi]`.

Verifikasi yang sudah dijalankan pada run 15–16 Des 2026 (bukan asumsi):

| Yang diuji | Cara | Hasil |
|---|---|---|
| Sintaks keenam skrip | `bash -n` | lolos |
| Deteksi disk `05-preflight.sh` | `--self-test` (fixture `lsblk -P` + `blkid`) | **6/6 lulus**: disk kosong dipilih, LVM tanpa disk kosong ditolak, disk berisi data ditolak, signature sisa ditolak, root di seluruh disk tidak diusulkan, kandidat terbesar dipilih |
| Penamaan NVMe (`nvme0n1p1`) | fixture terpisah | induk terbaca `nvme0n1`, disk kosong `nvme1n1` terdeteksi |
| Jalan nyata di Linux | Ubuntu 26.04 (WSL), mode periksa | skrip berjalan penuh: OS 26.04 → saran 4.14, gateway/DNS/unduhan OK, tidak mengusulkan disk sistem |
| `05-preflight.sh` — root besar tanpa disk kosong (kasus `soc-siem` 60 GiB sekarang) | dijalankan 20 Des di Ubuntu 26.04 (WSL, root 955 GB bebas) | cabang baru: “tidak ada disk kosong, tetapi /var sudah punya 955 GB bebas (≥ 40 GB)” + “ruang siap” + saran melewati `--apply`; `--self-test` tetap 6/6 |
| Gerbang versi installer | blok cek OS dijalankan untuk 4.9 / 4.13 / 4.14 / 4.15 | 4.9 & 4.13 → PERINGATAN, 4.14 & 4.15 → didukung |
| Daftar OS resmi | unduh `wazuh-install.sh` 4.9 & 4.14, baca blok `check_dist` | 4.9 berhenti di 24.04 (baris 980–990); 4.14 memuat 26.04 (baris 1038–1048, daftar di 1051–1057) |
| `40-isi-laporan.sh` — pemilihan alert | 4 baris `alerts.json` tiruan (agent 000/001, dpkg/PAM/sudo) | memilih alert **agent 000 auth terakhir** (rule 5403, 23:50:07), bukan alert agent 001 atau alert dpkg yang lebih tua |
| `40-isi-laporan.sh` — urutan & isi | dijalankan di Ubuntu 26.04 (WSL) | 11 baris bernomor keluar berurutan, `[isi]` 8–11 jujur "belum ada" saat alert belum ada; IP diambil dari antarmuka rute default (bukan `lo`) |
| `55-check-host-access.sh` — kondisi nyata | dijalankan di host ini (16 Des 23:57) | 0 lulus / 4 masalah: adapter VMnet11 tidak ada, tidak ada rute, gateway diam, 443 timeout — sesuai diagnosis §0 |
| `55-check-host-access.sh` — jalur sukses | `SIEM_IP=example.com` | TCP 443 + `HTTP 200` + judul halaman terbaca (membuktikan pembacaan kode HTTPS benar) |
| Logika ekstraksi kata sandi & penyaring alert (run sebelumnya) | berkas tiruan berformat asli Wazuh | lolos |
| `25-bukti-offline.sh` — sintaks & jalan nyata | `bash -n`, lalu dijalankan di Ubuntu 26.04 (WSL) tanpa Wazuh dan tanpa unduhan | 11 baris bernomor keluar ke `/root/js-05-laporan-isi.txt`; status jujur "TIDAK TERPASANG" |
| `25-bukti-offline.sh` — pemilihan alert | `alerts.json` tiruan: agent 000 sudo 23:10, agent 000 auth 23:12, agent 001 dpkg 23:05 | memilih **5403 / 23:12:31** (agent 000 auth terbaru), bukan dpkg agent 001 |
| Semua URL raw skrip | `curl -o /dev/null -w %{http_code}` dari host | 6/6 → **200** (jadi kegagalan `curl` di VM bukan 404 repo, melainkan jaringan VM) |
| `60-isi-docx.py` — pengisian dokumen | draf asli + keluaran nyata `25-bukti-offline.sh` (nilai uji), `--hapus-catatan` | **11/11** penanda terisi, sisa `[isi` = 0, catatan status terhapus, Word membuka tanpa repair, ekspor PDF **4 halaman / 928 kata** (sebelumnya 934), tidak ada teks terpotong/tumpang tindih |
| `60-isi-docx.py` — batas aman | tanpa `--hapus-catatan`; berkas nilai kurang | kalimat petunjuk `[isi #1]-[isi #11]` tidak ikut diganti (dilaporkan terpisah); nomor tanpa nilai → penanda dibiarkan + peringatan, exit code 2 |
| `70-cek-disk-guest.py` — baca disk tanpa VMware Tools | dijalankan di host ini 20 Des 23:3x pada `soc-siem.vmdk` yang sedang dipakai VM hidup | `info` → `stepen-VMware-Virtual-Platform`, Ubuntu 26.04.1, user `stepen`, `/var/ossec` tidak ada, `wtmp` 0 byte, tanpa penanda live; `cat /etc/netplan/01-network-manager-all.yaml` cocok dengan isi konsol |

Referensi:
[1] https://documentation.wazuh.com/4.9/quickstart.html (kebutuhan 4 vCPU / 8 GiB / 50 GB,
daftar OS, perintah `wazuh-install.sh -a`) ·
[2] `wazuh-install.sh` 4.9 dan 4.14 (`check_dist`, `checks_health`, opsi `-i`) ·
[3] konsol `fw-core` dan berkas `vmnetdhcp.conf`, `netmap.conf`, registry `VMnetConfig\vmnet11`.
