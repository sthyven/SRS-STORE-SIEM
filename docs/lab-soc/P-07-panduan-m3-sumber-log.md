# P-07 — Checkpoint M3: Semua Sumber Log Terpusat (panduan kerja)

Dokumen kerja untuk **RKS301 P-07 (Pekan 7, Milestone M3)**. Isinya: kondisi lab
yang **sudah diperiksa sendiri dari berkas disk `soc-siem`** (bukan asumsi), urutan
langkah agar empat jenis sumber log masuk ke SIEM, cara membuktikan C-1…C-6 di depan
dosen, kebijakan retensi, dan daftar hal yang masih harus dikerjakan di konsol VM.

Pemeriksaan terakhir: **26 Des 2026, 18:20 WIB** — VM `soc-siem` **di-suspend**
(`.vmss` 26 Des 00:30), VMware Workstation terbuka, `vmrun list` = 0 VM menyala.
Semua fakta di §0 dibaca langsung dari `soc-siem.vmdk` dengan
`scripts/70-cek-disk-guest.py` dan dari tangkapan layar konsol 25–26 Des.

---

## 0. Kondisi terverifikasi (26 Des 2026)

| Hal | Temuan | Cara cek |
|---|---|---|
| Sistem | Ubuntu **26.04.1 LTS**, hostname `stepen-VMware-Virtual-Platform`, pengguna `stepen` | `70-cek-disk-guest.py info` |
| Jaringan | `ens33` **10.10.11.10/24**, gateway 10.10.11.1, DNS 1.1.1.1 + 8.8.8.8 | `/etc/netplan/90-NM-14f59568-….yaml` (dibuat NetworkManager dari profil `netplan-ens33`) |
| Wazuh | **4.14.12-1** untuk `wazuh-manager`, `wazuh-indexer`, `wazuh-dashboard` (+ filebeat) | `/var/lib/dpkg/status`, `dpkg-query -W` di layar konsol |
| Layanan | ketiga unit `active` dan **enabled** saat boot (`multi-user.target.wants`) | symlink systemd + `systemctl is-active` di konsol |
| Port | `443` (node/dashboard) dan `1514` (remoted) di `0.0.0.0`; `55000` API; `9200` **hanya loopback** | `ss -ltnp` di konsol 25 Des 23:59 |
| Firewall host | **ufw mati** (`ENABLED=no`) | `/etc/ufw/ufw.conf` |
| Alert pertama | **83 alert**, 26 Des 00:32:16 → 01:10:57 (+08:00), semuanya `agent.id 000`, lokasi `journald` | `/var/ossec/logs/alerts/alerts.json` |
| Agen | **belum ada** — `client.keys` kosong, `<remote>` hanya `secure` 1514/tcp | `/var/ossec/etc/client.keys`, `ossec.conf` |
| Zona waktu | **Asia/Kuala_Lumpur (+08:00)**, yaitu **1 jam lebih maju dari WIB** | `/etc/timezone`, symlink `/etc/localtime` |
| NTP | `chrony` aktif tapi memakai pool internet `*.ntp.ubuntu.com` (bukan gateway lab) | `/etc/chrony/sources.d/ubuntu-ntp-pools.sources` |
| Decoder firewall | Wazuh **sudah membawa** decoder `pf` untuk `filterlog` (`0455-pfsense_decoders.xml`) dan rule `87700–87702` | `ruleset/decoders`, `ruleset/rules` |

**Yang belum ada dan menjadi inti M3:** syslog jarak jauh dari `fw-core`, agen di
`cli-lnx` / `srv-win` / `srv-web`, jam seragam, retensi, dan uji negatif.

> Catatan penting dari berkas rule: rule **87701** (pfSense/OPNsense *drop event*)
> memakai `<options>no_log</options>`, jadi paket yang diblok **tidak** masuk
> `alerts.json`/dashboard. Untuk M3 perlu rule anak (sudah disiapkan di
> `scripts/80-siapkan-syslog-m3.py` → rule lokal **100200** level 5).

### 0.1 Anggaran RAM host (jangan dilewati)

Host Windows hanya punya **15,3 GiB** RAM (3,5 GiB bebas saat VMware terbuka).
Alokasi VM sekarang: `soc-siem` 8192 · `fw-core` 4096 · `srv-web` 8192 ·
`cli-lnx` 8192 · `srv-win` 4096 · `soc-ir` 8192 MB — **tidak mungkin** dinyalakan
bersamaan. Untuk demo M3, pakai anggaran ini dan ubah `memsize` saat VM **mati**:

| VM | Untuk M3 | RAM |
|---|---|---|
| `fw-core` | selalu (gerbang + syslog + NTP) | 2048–4096 |
| `soc-siem` | selalu (SIEM) | 6144 |
| satu endpoint (cli-lnx **atau** srv-web) | bergiliran | 2048 |
| `srv-win` | hanya saat merekam bukti C-2 | 2048–4096 |

Sisa ±1,5–2 GiB untuk Windows. Rekam bukti per sumber (screenshot + kueri) lalu
matikan endpoint sebelum menyalakan yang lain; tulis urutannya di logbook.

### 0.2 Temuan lama yang masih berlaku

- `srv-win` masih punya **tiga adapter** (VMnet11, VMnet12, VMnet13); P-03 hanya
  mengizinkan **VMnet12 / 10.10.12.21**. Cabut dua lainnya sebelum agen dipasang,
  kalau tidak alamat keluar-masuk bisa lewat zona yang salah.
- Dashboard dari desktop Windows butuh jalur: host **tidak** punya adapter VMnet11
  (`UseAdapter = 0`). Dua cara ada di `JS-05-panduan-wazuh-soc-siem.md` §6
  (Cara A: tambah adapter host ke VMnet11; Cara B: host masuk Zona Klien lewat fw-core).

---

## 1. Peta sumber log yang wajib masuk (KM-1)

| # | Host | Zona / IP | Jenis log | Jalur kirim | Peristiwa pembukti |
|---|---|---|---|---|---|
| 1 | `cli-lnx` | Klien / 10.10.13.30 | `auth.log` (sshd, sudo) | **Agen Wazuh** TCP 1514 | login SSH gagal (`Failed password`), `sudo` |
| 2 | `srv-win` | Server / 10.10.12.21 | Security event log | **Agen Wazuh** TCP 1514 | logon gagal **4625**, akun baru **4720** |
| 3 | `fw-core` | SOC-LAN / 10.10.11.1 | `filterlog` (pf) | **syslog jarak jauh** UDP 514 | paket diblok aturan lintas zona (P-03) |
| 4 | `srv-web` | Server / 10.10.12.20 | access log web | **Agen Wazuh** TCP 1514 | permintaan **404** dari klien |

`fw-core` satu-satunya sumber **tanpa agen**. Penerima syslog di `soc-siem` harus
dibatasi hanya untuk `10.10.11.1`; membuka 514 untuk semua alamat = celah.

---

## 2. Urutan kerja yang disarankan (dan gate-nya)

Kerjakan berurutan; jangan lanjut sebelum gate lolos, supaya kalau demo gagal
kita tahu langkah mana yang belum.

| Langkah | Di mana | Hasil | Gate (harus lolos) |
|---|---|---|---|
| 1 | `soc-siem` | penerima syslog terbatas + rule 100200 | `ss -lunp` menampilkan **UDP 514**, `wazuh-analysisd -t` OK |
| 2 | `fw-core` GUI | target remote syslog ke 10.10.11.10:514 | `logger` dari fw-core muncul di dashboard |
| 3 | `soc-siem` | `filterlog` terurai (srcip/dstip/action) | `wazuh-logtest` menampilkan field, alert rule 100200 muncul |
| 4 | 3 endpoint | agen terdaftar (`agent.id` 001–003) | `agent_control -l` = Active, alert tiap sumber muncul |
| 5 | semua host | jam seragam WIB, NTP ke gateway zona | selisih `date -u +%s` antar host **≤ 2 detik** |
| 6 | `soc-siem` | kebijakan retensi 7 hari + hitung disk | policy terbaca di indexer, data tertua bisa dicari |
| 7 | `atk-kali`/`soc-ir` | uji negatif C-6 | syslog dari alamat asing **tidak** masuk SIEM |

---

## 3. Langkah 1 — penerima syslog di `soc-siem` (skrip, aman diulang)

Skrip baru: `scripts/80-siapkan-syslog-m3.py` (dry-run bawaannya; menulis hanya
dengan `--apply`). Yang dilakukannya: menambah blok `<remote>` **hanya** untuk
`10.10.11.1`, menulis rule lokal `100200-opnsense-blok.xml`, memvalidasi dengan
`/var/ossec/bin/wazuh-analysisd -t`, mengembalikan cadangan kalau validasi gagal,
lalu restart `wazuh-manager` dan mencetak bukti.

```bash
cd ~/Documents
sudo curl -fsSLO https://raw.githubusercontent.com/sthyven/SRS-STORE-SIEM/main/docs/lab-soc/scripts/80-siapkan-syslog-m3.py
python3 80-siapkan-syslog-m3.py                  # baca rencana, tidak menulis
sudo python3 80-siapkan-syslog-m3.py --apply     # terapkan + restart + bukti
```

Hasil yang harus terlihat di blok `<remote>` (`sudo grep -A6 '<connection>syslog' /var/ossec/etc/ossec.conf`):

```xml
  <remote>
    <connection>syslog</connection>
    <port>514</port>
    <protocol>udp</protocol>
    <allowed-ips>10.10.11.1</allowed-ips>
    <local_ip>10.10.11.10</local_ip>
  </remote>
```

Gate:

```bash
sudo systemctl is-active wazuh-manager          # active
sudo ss -lunp | grep ':514 '                    # wazuh-remoted, 10.10.11.10:514
sudo tail -n 5 /var/ossec/logs/ossec.log | grep -i -e remote -e syslog
```

Kalau `514` tidak muncul: cek `sudo wazuh-analysisd -t` dan
`sudo journalctl -u wazuh-manager -n 30 --no-pager`. Port < 1024 dibuka oleh
proses root; jangan jalankan manager sebagai pengguna biasa.

---

## 4. Langkah 2 — `fw-core`: kirim `filterlog` ke SIEM

Semua di **GUI OPNsense**, dari `soc-siem` buka `https://10.10.11.1` (bukan dari WAN):

1. **System → Settings → Logging**, tab **Remote**, klik **+**.
2. Isi: **Enabled** ✔ · **Transport** `UDP(4)` · **Hostname** `10.10.11.10` ·
   **Port** `514` · **Applications** `filterlog` (atau kosongkan = semua) ·
   **Levels**/`Facilities` kosongkan dulu · **Description** `wazuh-soc-siem`.
3. **Jangan centang rfc5424 dulu.** Decoder `pf` bawaan Wazuh mencontohkan format
   BSD `… filterlog: 5,,,1000000103,em1,match,block,in,…`; kalau tetap ingin
   rfc5424, buktikan dulu di `wazuh-logtest` (§5) bahwa field tetap terisi.
4. **Save** lalu **Apply**.

Lalu pastikan jalurnya diizinkan di **Firewall → Rules → LAN** (tambahkan di atas
rule *Default allow LAN to any*, supaya jelas dan tercatat):

| Action | Interface | Protocol | Source | Destination | Port | Log |
|---|---|---|---|---|---|---|
| Pass | LAN | UDP | `LAN address` | `10.10.11.10` (alias `SIEM`) | 514 | ✔ |

Aturan blok P-03 di tab LAN (`LAN net → NET_SRV`, `LAN net → NET_CLI`) tidak
mengganggu karena tujuan syslog ada di NET_SOC.

Gate (dari **fw-core**, menu `8) Shell`):

```sh
logger -n 10.10.11.10 -P 514 -t M3-UJI "halo dari fw-core"
tcpdump -ni em1 udp port 514 -c 3      # opsional: bukti paket keluar
```

Dalam ±10 detik, di dashboard `Threat Hunting → Events` cari `M3-UJI` atau
`agent.id:000 AND location:10.10.11.1`. Kalau tidak muncul: lihat
`sudo grep -i "remote\|not allowed" /var/ossec/logs/ossec.log` di soc-siem.

---

## 5. Langkah 3 — pastikan log firewall **terurai**, bukan satu baris teks

Contoh baris `filterlog` OPNsense (IPv4, TCP diblok):

```
filterlog: 5,16,2,1000000103,em1,match,block,in,4,0x0,,64,14671,0,DF,6,tcp,60,10.10.13.30,10.10.12.21,54321,445,0,S
```

Uji decoder bawaan (paste satu baris di atas):

```bash
sudo /var/ossec/bin/wazuh-logtest
# tempel baris filterlog, lalu lihat blok "decoder" dan "srcip/dstip/action"
```

Harapan: `decoder: pf` + anak-anaknya, field **srcip**, **dstip**, **srcport**,
**dstport**, **action=block**, **protocol=tcp**. Kalau `decoder` kosong/`unknown`:
berarti format yang dikirim OPNsense bukan yang diharapkan (rfc5424 / hostname
berbeda) — kembalikan ke UDP polos di §4 lalu uji lagi.

Bukti C-2 untuk firewall: picu satu paket yang diblok (dari `cli-lnx`:
`nc -zv 10.10.12.21 3389`), lalu cari di dashboard. Block murni dari rule 87701
**tidak** tampil karena `no_log`; yang tampil adalah rule lokal **100200**
(level 5, ditulis skrip §3). Kalau 100200 belum muncul, pastikan file
`/var/ossec/etc/rules/100200-opnsense-blok.xml` ada dan manager sudah direstart.

---

## 6. Langkah 4 — agen Wazuh di tiga endpoint

Syarat: tiap endpoint sudah punya IP zona yang benar (P-03 §6) dan bisa
`ping 10.10.11.10`. Rule firewall OPT1/OPT2 → SIEM TCP **1514–1515** sudah
disiapkan di P-03.

**Linux (`cli-lnx`, `srv-web`)** — di endpoint, sebagai root:

```bash
curl -fsSL https://packages.wazuh.com/key/GPG-KEY-WAZUH \
  | gpg --dearmor -o /usr/share/keyrings/wazuh.gpg
echo "deb [signed-by=/usr/share/keyrings/wazuh.gpg] https://packages.wazuh.com/4.x/apt/ stable main" \
  | tee /etc/apt/sources.list.d/wazuh.list
apt update
WAZUH_MANAGER='10.10.11.10' WAZUH_AGENT_NAME='cli-lnx' apt install -y wazuh-agent
systemctl daemon-reload && systemctl enable --now wazuh-agent
```

`log_format` yang perlu ada di `/var/ossec/etc/ossec.conf` endpoint:

```xml
<localfile><log_format>syslog</log_format><location>/var/log/auth.log</location></localfile>
<localfile><log_format>apache</log_format><location>/var/log/apache2/access.log</location></localfile>
```

(Pakai `nginx`/`access_log` bila `srv-web` memakai nginx; cek dulu
`ls /var/log/apache2 /var/log/nginx`.)

**Windows (`srv-win`)** — PowerShell sebagai Administrator, setelah adapter
dikembalikan ke satu VMnet12 dan IP 10.10.12.21:

```powershell
msiexec.exe /i wazuh-agent-4.14.12-1.msi /q WAZUH_MANAGER="10.10.11.10" WAZUH_AGENT_NAME="srv-win"
Restart-Service WazuhSvc
```

Aktifkan audit yang dibutuhkan (logon gagal, akun baru):

```powershell
auditpol /set /subcategory:"Logon" /failure:enable
auditpol /set /subcategory:"User Account Management" /success:enable
```

Gate di `soc-siem`:

```bash
sudo /var/ossec/bin/agent_control -l          # 001/002/003 status Active
sudo tail -n 5 /var/ossec/logs/ossec.log | grep -i "agent"
```

Uji tiap sumber (catat jam + IP sumber sebelum menekan tombol):

| Sumber | Perintah uji | Alert yang diharapkan |
|---|---|---|
| cli-lnx | `ssh salah@10.10.13.30` (3×) atau `sudo -k; sudo -S true <<< salah` | rule 5710/5760 (sshd), 5401 (sudo gagal) |
| srv-win | 3× login salah di RDP/konsol, lalu buat user `uji.m3` | 60122 (4625), 60108/60110 (4720) |
| srv-web | `for i in $(seq 20); do curl -s -o /dev/null http://10.10.12.20/tidak-ada-$i; done` dari cli-lnx | 31101/31103 (404 berulang) |
| fw-core | `nc -zv 10.10.12.21 3389` dari cli-lnx | 100200 (blok lintas zona) |

> Nomor rule bisa berbeda tergantung ruleset; **salin nomor yang benar-benar
> muncul** — jangan mengarang. Dashboard: `Threat Hunting → Events`, saring
> `agent.id` atau `rule.id`.

---

## 7. Langkah 5 — jam seragam (KM-2, C-4)

Dua masalah berbeda: **zona waktu** dan **sinkronisasi**. Di `soc-siem` sekarang
keduanya belum benar: zona `Asia/Kuala_Lumpur` (+08:00, 1 jam lebih maju dari WIB)
dan `chrony` memakai pool internet, bukan gateway lab.

1. **Samakan zona waktu** semua host ke `Asia/Jakarta` (WIB):
   ```bash
   sudo timedatectl set-timezone Asia/Jakarta && timedatectl
   ```
   Windows: *Settings → Time & Language → Date & time* → zona **(UTC+07:00) Jakarta**.
2. **NTP di fw-core**: **Services → Network Time → General** → *Enable NTP server*,
   pilih interface **LAN, OPT1, OPT2** (jangan WAN) → **Save/Apply**.
3. **Arahkan host ke gateway zonanya**:
   ```bash
   # Linux (chrony; skrip §3 bisa sekaligus: --ntp 10.10.11.1)
   echo "server 10.10.11.1 iburst prefer" | sudo tee /etc/chrony/conf.d/60-lab-ntp.conf
   sudo systemctl restart chrony && chronyc sources -v && timedatectl
   # opsional, supaya murni gateway lab: matikan pool internet bawaan Ubuntu
   sudo mv /etc/chrony/sources.d/ubuntu-ntp-pools.sources /etc/chrony/sources.d/ubuntu-ntp-pools.sources.off
   ```
   ```powershell
   # Windows
   w32tm /config /manualpeerlist:"10.10.12.1" /syncfromflags:manual /reliable:yes /update
   Restart-Service w32time; w32tm /resync; w32tm /query /status
   ```
4. **Gate C-4** — jalankan hampir bersamaan di semua host, selisih harus ≤ 2 detik:
   ```bash
   date -u +"%s %F %T UTC"
   ```
   Simpan keluaran keenam host (6 screenshot / satu tabel) sebagai bukti C-4.

---

## 8. Langkah 6 — retensi minimal 7 hari

Kebijakan default Wazuh **tidak menghapus** indeks alert, jadi yang perlu
ditetapkan adalah batas retensi + bukti bahwa disk cukup.

1. Ukur dulu pemakaian nyata:
   ```bash
   sudo du -sh /var/lib/wazuh-indexer
   sudo curl -s --cacert /etc/filebeat/certs/root-ca.pem -u admin \
     "https://127.0.0.1:9200/_cat/indices/wazuh-alerts-*?v&h=index,docs.count,pri.store.size"
   ```
2. Hitung proyeksi: `ukuran_harian × 7` harus < ruang bebas `/var`
   (`df -h /var`). Pada lab ini root 60 GiB dengan 44,9 GB bebas (terlihat di
   keluaran installer 25 Des) — jauh cukup untuk 7 hari alert lab
   (ratusan–ribuan event/hari).
3. Tetapkan kebijakan **delete 7 hari** (lampiran §12) dan catat di laporan:
   nama policy, pola indeks, umur, siapa yang mengubah.
4. Bukti C-5: tampilkan policy + **data tertua yang masih bisa dicari**
   (alert 26 Des 00:32:16) lewat pencarian dashboard dengan rentang waktu penuh.

---

## 9. Langkah 7 — uji negatif C-6 (syslog dari alamat asing)

Dua lapis yang harus dibuktikan; pilih sesuai waktu:

**A. Ditolak firewall (cepat).** Dari `atk-kali` (10.10.13.40) atau `cli-lnx`
(10.10.13.30) — zona Klien hanya diizinkan ke SIEM 1514–1515:

```bash
logger -n 10.10.11.10 -P 514 -d -t UJI-ASING "syslog palsu dari zona klien"
```

Harapan: tidak muncul di dashboard; di **Firewall → Log Files → Live View**
terlihat blok ke `10.10.11.10:514`. Screenshot keduanya = bukti C-6.

**B. Ditolak penerima (lebih kuat, buktikan `allowed-ips` bekerja).** Lakukan dari
`soc-ir` (10.10.11.20) yang berada di zona SOC yang sama, jadi firewall
mengizinkan:

```bash
logger -n 10.10.11.10 -P 514 -d -t UJI-ASING "syslog dari 10.10.11.20"
```

Harapan: paket **ditolak manager**; di `soc-siem`:
`sudo grep -i "not allowed\|10.10.11.20" /var/ossec/logs/ossec.log`.
Kalau justru masuk, `allowed-ips` salah (mis. `10.10.11.0/24`) — perbaiki.

---

## 10. Tabel bukti C-1…C-6 (untuk demo 10 menit)

| Kode | Yang diminta | Cara membuktikan | Berkas bukti |
|---|---|---|---|
| **C-1** | Diagram topologi berlabel IP + zona | gambar dari JS-04 (M1), perbarui IP aktual | gambar topologi di laporan M3 |
| **C-2** | 4 jenis sumber aktif | dosen memicu 1 peristiwa; temukan < 2 menit di dashboard | 4 screenshot `Threat Hunting → Events` |
| **C-3** | Satu kueri, 4 sumber | satu kueri dashboard (lihat di bawah) + kolom sumber | screenshot kueri + hasil |
| **C-4** | Jam seragam ≤ 2 dtk | `date -u +%s` di 6 host, tabel selisih | 6 screenshot / 1 tabel |
| **C-5** | Retensi ≥ 7 hari | policy + data tertua yang bisa dicari | screenshot policy + pencarian 26 Des |
| **C-6** | Syslog alamat asing ditolak | §9 A/B | screenshot Live View + `ossec.log` |

Kueri C-3 (satu kueri, empat sumber; `location` fw-core = IP pengirim syslog):

```
agent.name:("cli-lnx" or "srv-win" or "srv-web" or "stepen-VMware-Virtual-Platform")
  or location:"10.10.11.1"
```

Tambahkan kolom **agent.name**, **location**, **rule.id**, **timestamp** pada
tabel hasil. Kalau nama agent berbeda (hostname vs nama agen), sesuaikan dengan
nilai yang benar-benar muncul — `agent_control -l` memberi daftar nama resminya.

---

## 11. Isi laporan M3 (tenggat P-07)

1. **Diagram topologi** berlabel IP + zona (C-1) — perbarui dari M1.
2. **Tabel sumber log**: host, OS, jenis log, jalur kirim, agent id, contoh peristiwa.
3. **Bukti C-1…C-6** (screenshot + teks kueri + keluaran perintah).
4. **Kebijakan retensi**: nama policy, pola indeks, umur, perhitungan disk 7 hari.
5. **Daftar kekurangan yang belum tertutup + rencana** (Papan Masalah Tim,
   prioritas Tinggi untuk temuan saat demo).
6. **Lampiran log mentah**: `filterlog` mentah, `alerts.json` 3 baris, `ossec.log`
   saat penerimaan syslog, keluaran `agent_control -l`.
7. **Logbook**: jam mulai/selesai (WIB), pembagian tugas, kendala → penyebab →
   tindakan → hasil uji ulang.

---

## 12. Lampiran

### 12.1 Policy retensi 7 hari (OpenSearch ISM di Wazuh indexer)

Simpan sebagai `~/retensi-7hari.json`, lalu kirim (curl akan meminta kata sandi
`admin`; **jangan** menaruh kata sandi di berkas repo):

```json
{
  "policy": {
    "description": "Retensi alert lab M3 - hapus setelah 7 hari",
    "default_state": "hot",
    "states": [
      {"name": "hot", "actions": [], "transitions": [
        {"state_name": "hapus", "conditions": {"min_index_age": "7d"}}]},
      {"name": "hapus", "actions": [{"delete": {}}], "transitions": []}
    ],
    "ism_template": [{"index_patterns": ["wazuh-alerts-4.x-*"], "priority": 100}]
  }
}
```

```bash
sudo curl -s --cacert /etc/filebeat/certs/root-ca.pem -u admin -X PUT \
  -H 'Content-Type: application/json' \
  --data-binary @/home/stepen/retensi-7hari.json \
  "https://127.0.0.1:9200/_plugins/_ism/policies/retensi-7hari?pretty"
# indeks yang SUDAH ada tidak otomatis ikut templat — daftarkan:
sudo curl -s --cacert /etc/filebeat/certs/root-ca.pem -u admin -X POST \
  "https://127.0.0.1:9200/_plugins/_ism/add/wazuh-alerts-4.x-*?pretty"
```

Bukti C-5 = keluaran `GET /_plugins/_ism/policies/retensi-7hari` + daftar indeks
dengan `creation.date` paling tua.

### 12.2 Skrip yang dipakai di dokumen ini

| Skrip | Jalan di | Kegunaan |
|---|---|---|
| `scripts/80-siapkan-syslog-m3.py` | `soc-siem` (root) | pasang penerima syslog terbatas + rule 100200 + validasi + bukti |
| `scripts/81-m3-cek-sumber.sh` | `soc-siem` (root) | ringkasan C-2/C-3: UDP 514, blok remote, agen, jumlah alert per agen/location → `/root/m3-cek-sumber.txt` |
| `scripts/82-m3-cek-waktu.sh` | tiap host Linux | bukti C-4: epoch UTC + zona waktu + status NTP (bandingkan `epoch=` antar host) |
| `scripts/83-m3-syslog-negatif.sh` | host selain fw-core (`soc-ir`, `cli-lnx`) | bukti C-6: kirim syslog bertanda `M3-NEGATIF-<epoch>` lalu cetak cara cek penolakannya |
| `scripts/84-m3-retensi.sh` | `soc-siem` (root) | bukti C-5: policy ISM, indeks alert urut `creation.date`, dokumen tertua, kapasitas disk |
| `scripts/85-pasang-retensi-m3.py` | `soc-siem` (root) | tetapkan policy retensi 7 hari (ISM) + daftarkan indeks; `--apply` untuk menulis, tanpa itu dry-run |
| `scripts/20-verify-wazuh.sh` | `soc-siem` | status 3 layanan (Bukti 2A) |
| `scripts/70-cek-disk-guest.py` | Windows | baca disk guest tanpa boot (fakta §0) |

### 12.3 Perintah panjang untuk demo (satu terminal, siap tempel)

```bash
# soc-siem: bukti penerimaan + isi alert terakhir
sudo ss -lunp | grep ':514 ' ; sudo tail -n 3 /var/ossec/logs/alerts/alerts.json
# endpoint Linux: uji 404 ke srv-web (dari cli-lnx)
for i in $(seq 20); do curl -s -o /dev/null "http://10.10.12.20/tidak-ada-$i"; done
# fw-core shell: uji blok lintas zona (dari cli-lnx) lalu lihat Live View
nc -zv 10.10.12.21 3389
```

---

## 13. Yang belum bisa dikerjakan dari Windows

Semua langkah di atas butuh **login ke dalam VM** (kata sandi `sudo` hanya kamu
yang tahu; jangan disimpan di repo) dan **GUI OPNsense** (hanya terbuka dari zona
LAN/OPT). Dari sisi Windows saya hanya bisa membaca disk `soc-siem` dan
menyiapkan skrip/dokumen. Jadi status run ini: **fakta terverifikasi + skrip +
panduan**, bukan konfigurasi yang sudah diterapkan.
