#!/usr/bin/env bash
# 05-preflight.sh — periksa & siapkan VM SIEM sebelum Wazuh dipasang (JS-05).
#
# Fungsi:
#   1) Menilai kelayakan VM: rilis OS vs dukungan installer, vCPU/RAM, IP statis,
#      gateway, DNS, dan akses packages.wazuh.com.
#   2) Menganalisis disk: apakah /var/lib/wazuh-indexer punya ruang cukup, apakah
#      ada LVM yang masih punya ruang bebas, dan apakah ada disk kosong yang bisa
#      dipakai sebagai disk data.
#   3) (opsional) Menyiapkan disk data: partisi GPT + ext4 + mount + /etc/fstab.
#   4) Menulis ringkasan ke /root/js-05-preflight.txt (bahan Bukti 1A).
#
# Pakai:
#   sudo bash 05-preflight.sh                 # hanya periksa (tidak mengubah apa pun)
#   sudo bash 05-preflight.sh --self-test     # uji logika deteksi tanpa menyentuh disk
#   sudo bash 05-preflight.sh --apply --yes   # siapkan disk kosong jadi /var/lib/wazuh-indexer
#   sudo bash 05-preflight.sh --apply --disk /dev/sdb --yes
#
# AMAN: tanpa --apply skrip ini tidak menulis apa pun ke disk. Dengan --apply,
# skrip HANYA menyentuh disk yang benar-benar kosong (tanpa partisi, tanpa
# signature filesystem/LVM), dan menolak disk yang menampung / atau /var.
set -euo pipefail

MOUNT_POINT="/var/lib/wazuh-indexer"
MIN_FREE_GB="${MIN_FREE_GB:-40}"       # rekomendasi Wazuh: 50 GB; 40 GB batas lab
EXPECTED_NET="10.10.11."              # Zona SOC (VMnet11)
EXPECTED_IP="${EXPECTED_IP:-10.10.11.10}"
WAZUH_VERSION="${WAZUH_VERSION:-4.14}"
REPORT="/root/js-05-preflight.txt"

APPLY=0; ASSUME_YES=0; SELF_TEST=0; DATA_DISK=""
while (($#)); do
  case "$1" in
    --apply) APPLY=1 ;;
    --yes|-y) ASSUME_YES=1 ;;
    --self-test) SELF_TEST=1 ;;
    --disk) DATA_DISK="${2:-}"; shift ;;
    -h|--help) sed -n '2,26p' "$0"; exit 0 ;;
    *) echo "argumen tidak dikenal: $1 (lihat --help)" >&2; exit 2 ;;
  esac; shift
done

if [[ -w /root ]] && [[ -z "${PREFLIGHT_NO_REPORT:-}" ]]; then
  exec > >(tee -a "$REPORT") 2>&1
fi

say()  { printf '\n\033[1m== %s ==\033[0m\n' "$*"; }
ok()   { printf '  \033[32mOK\033[0m      %s\n' "$*"; }
warn() { printf '  \033[33mPERIKSA\033[0m %s\n' "$*"; }
bad()  { printf '  \033[31mMASALAH\033[0m %s\n' "$*"; }
info() { printf '  %s\n' "$*"; }

# ---------------------------------------------------------------- deteksi disk
# lsblk -P menghasilkan: NAME="sdb" SIZE="64424509440" TYPE="disk" FSTYPE="" MOUNTPOINT=""
LSBLK_OUT="${LSBLK_FIXTURE:-}"
BLKID_OUT="${BLKID_FIXTURE:-}"

lsblk_p() {
  if [[ -n "$LSBLK_OUT" ]]; then cat "$LSBLK_OUT"; else lsblk -P -b -o NAME,SIZE,TYPE,FSTYPE,MOUNTPOINT; fi
}
blkid_p() {
  if [[ -n "$BLKID_OUT" ]]; then cat "$BLKID_OUT"; return 0; fi
  command -v blkid >/dev/null 2>&1 || return 0
  blkid -p "$1" 2>/dev/null || true
}

# Ambil nilai field dari satu baris lsblk -P
field() {
  local key="$1" tok val
  for tok in $2; do
    [[ "$tok" == "$key="* ]] || continue
    val="${tok#"$key="}"
    val="${val%\"}"; val="${val#\"}"
    printf '%s\n' "$val"
    return 0
  done
  return 0
}

# Nama induk dari sebuah partisi: sda1 -> sda ; nvme0n1p1 -> nvme0n1
parent_of() {
  local n="$1" cand
  for cand in "${!TYPE_OF[@]}"; do
    [[ "${TYPE_OF[$cand]}" == "disk" ]] || continue
    [[ "$n" == "$cand"* ]] || continue
    local rest="${n#"$cand"}"
    [[ "$rest" =~ ^p?[0-9]+$ ]] && { echo "$cand"; return 0; }
  done
  return 1
}

declare -A SIZE_OF=() TYPE_OF=() FS_OF=() MNT_OF=() HAS_CHILD=() CHILDREN=()

load_disks() {
  SIZE_OF=(); TYPE_OF=(); FS_OF=(); MNT_OF=(); HAS_CHILD=(); CHILDREN=()
  local line name
  while IFS= read -r line; do
    [[ "$line" == NAME=* ]] || continue
    name=$(field NAME "$line")
    [[ -n "$name" ]] || continue
    TYPE_OF[$name]=$(field TYPE "$line")
    SIZE_OF[$name]=$(field SIZE "$line")
    FS_OF[$name]=$(field FSTYPE "$line")
    MNT_OF[$name]=$(field MOUNTPOINT "$line")
    if [[ "${TYPE_OF[$name]}" != "disk" ]]; then
      local p; p=$(parent_of "$name") || continue
      HAS_CHILD[$p]=1
      CHILDREN[$p]+="$name(${TYPE_OF[$name]},${SIZE_OF[$name]},${FS_OF[$name]:-kosong}) "
    fi
  done < <(lsblk_p)
}

gb() { awk -v b="${1:-0}" 'BEGIN{printf "%.1f", b/1000000000}'; }

# Sumber yang sedang dipakai (root, /var, swap, LVM) — dipakai agar disk sistem
# tidak pernah diusulkan sebagai disk data, termasuk kasus root di seluruh disk
# (tanpa tabel partisi) seperti pada WSL atau image cloud.
MOUNTS_SRC="${MOUNTS_FIXTURE:-}"
load_used_sources() {
  if [[ -n "$MOUNTS_SRC" ]]; then cat "$MOUNTS_SRC"; return 0; fi
  if command -v findmnt >/dev/null 2>&1; then
    findmnt -rno SOURCE 2>/dev/null || true
  elif [[ -r /proc/mounts ]]; then
    awk '{print $1}' /proc/mounts
  fi
}

disk_in_use() {
  local n="$1" src
  while IFS= read -r src; do
    [[ -n "${src:-}" ]] || continue
    [[ "$src" == "/dev/$n" ]] && return 0
    [[ "$src" == /dev/"$n"p[0-9]* ]] && return 0
    [[ "$src" == /dev/"$n"[0-9]* ]] && return 0
  done < <(load_used_sources)

  # anak disk (partisi/LVM) yang ter-mount juga berarti disk dipakai
  local c
  for c in ${CHILDREN[$n]:-}; do
    c="${c%%(*}"
    [[ -n "${MNT_OF[$c]:-}" ]] && return 0
  done
  return 1
}

# Disk kandidat: tipe disk, >= 20 GB, tanpa partisi/anak, tanpa signature,
# dan tidak sedang dipakai sistem. Bila lebih dari satu, pilih yang terbesar.
MIN_DISK_BYTES=$((20 * 1000 * 1000 * 1000))
find_candidate() {
  local n sig best="" best_size=0
  for n in "${!TYPE_OF[@]}"; do
    [[ "${TYPE_OF[$n]}" == "disk" ]] || continue
    [[ -n "${HAS_CHILD[$n]:-}" ]] && continue          # sudah ada partisi/LVM
    [[ "${SIZE_OF[$n]:-0}" -lt "$MIN_DISK_BYTES" ]] && continue   # terlalu kecil
    if disk_in_use "$n"; then continue; fi             # menampung / atau /var
    sig=$(blkid_p "/dev/$n")
    [[ -n "$sig" ]] && continue                        # ada signature -> jangan disentuh
    if [[ "${SIZE_OF[$n]:-0}" -gt "$best_size" ]]; then best="$n"; best_size="${SIZE_OF[$n]:-0}"; fi
  done
  [[ -n "$best" ]] || return 1
  echo "$best"
}

# --------------------------------------------------------------- self-test
if [[ $SELF_TEST -eq 1 ]]; then
  tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
  fails=0; total=0

  run_case() { LSBLK_OUT="$1"; BLKID_OUT="$2"; MOUNTS_SRC="$3"; load_disks; }
  expect_cand() {  # $1 label, $2 harapan (nama disk atau "-" untuk tidak ada)
    local got; got=$(find_candidate || true); total=$((total+1))
    if [[ "$2" == "-" ]]; then
      if [[ -z "$got" ]]; then printf 'LULUS  %s\n' "$1"
      else printf 'GAGAL  %s (dapat %s, harus tidak ada)\n' "$1" "$got"; fails=$((fails+1)); fi
    else
      if [[ "$got" == "$2" ]]; then printf 'LULUS  %s (kandidat %s)\n' "$1" "$got"
      else printf 'GAGAL  %s (dapat %s, harus %s)\n' "$1" "${got:-<kosong>}" "$2"; fails=$((fails+1)); fi
    fi
  }

  # Kasus 1: root berpartisi + satu disk kosong 60 GB
  cat >"$tmp/a.lsblk" <<'EOF'
NAME="sda" SIZE="21474836480" TYPE="disk" FSTYPE="" MOUNTPOINT=""
NAME="sda1" SIZE="1073741824" TYPE="part" FSTYPE="vfat" MOUNTPOINT="/boot/efi"
NAME="sda2" SIZE="20392157184" TYPE="part" FSTYPE="ext4" MOUNTPOINT="/"
NAME="sdb" SIZE="64424509440" TYPE="disk" FSTYPE="" MOUNTPOINT=""
EOF
  : >"$tmp/a.blkid"; printf '/dev/sda2\n' >"$tmp/a.mounts"
  run_case "$tmp/a.lsblk" "$tmp/a.blkid" "$tmp/a.mounts"
  expect_cand "1 root berpartisi + sdb 60 GB kosong" sdb

  # Kasus 2: root LVM, tidak ada disk kosong -> harus lewat lvextend
  cat >"$tmp/b.lsblk" <<'EOF'
NAME="sda" SIZE="21474836480" TYPE="disk" FSTYPE="" MOUNTPOINT=""
NAME="sda1" SIZE="1073741824" TYPE="part" FSTYPE="vfat" MOUNTPOINT="/boot/efi"
NAME="sda2" SIZE="19327352832" TYPE="part" FSTYPE="LVM2_member" MOUNTPOINT=""
NAME="ubuntu--vg-ubuntu--lv" SIZE="19327352832" TYPE="lvm" FSTYPE="ext4" MOUNTPOINT="/"
EOF
  : >"$tmp/b.blkid"; printf '/dev/mapper/ubuntu--vg-ubuntu--lv\n' >"$tmp/b.mounts"
  run_case "$tmp/b.lsblk" "$tmp/b.blkid" "$tmp/b.mounts"
  expect_cand "2 root LVM tanpa disk kosong" -

  # Kasus 3: disk kedua sudah berisi partisi ter-mount -> tidak boleh disentuh
  cat >"$tmp/c.lsblk" <<'EOF'
NAME="sda" SIZE="21474836480" TYPE="disk" FSTYPE="" MOUNTPOINT=""
NAME="sda1" SIZE="21474836480" TYPE="part" FSTYPE="ext4" MOUNTPOINT="/"
NAME="sdb" SIZE="64424509440" TYPE="disk" FSTYPE="" MOUNTPOINT=""
NAME="sdb1" SIZE="64423496704" TYPE="part" FSTYPE="ext4" MOUNTPOINT="/data"
EOF
  : >"$tmp/c.blkid"; printf '/dev/sda1\n/dev/sdb1\n' >"$tmp/c.mounts"
  run_case "$tmp/c.lsblk" "$tmp/c.blkid" "$tmp/c.mounts"
  expect_cand "3 disk berisi data ditolak" -

  # Kasus 4: disk kosong tetapi ada signature sisa (pernah diformat) -> ditolak
  cat >"$tmp/d.lsblk" <<'EOF'
NAME="sda" SIZE="21474836480" TYPE="disk" FSTYPE="" MOUNTPOINT=""
NAME="sda1" SIZE="21474836480" TYPE="part" FSTYPE="ext4" MOUNTPOINT="/"
NAME="sdb" SIZE="64424509440" TYPE="disk" FSTYPE="" MOUNTPOINT=""
EOF
  echo '/dev/sdb: UUID="abcd" TYPE="ext4"' >"$tmp/d.blkid"; printf '/dev/sda1\n' >"$tmp/d.mounts"
  run_case "$tmp/d.lsblk" "$tmp/d.blkid" "$tmp/d.mounts"
  expect_cand "4 signature sisa ditolak" -

  # Kasus 5: root di SELURUH disk tanpa partisi (WSL/image cloud) + disk kecil
  cat >"$tmp/e.lsblk" <<'EOF'
NAME="sda" SIZE="858993459" TYPE="disk" FSTYPE="" MOUNTPOINT=""
NAME="sdd" SIZE="1099511627776" TYPE="disk" FSTYPE="" MOUNTPOINT=""
EOF
  : >"$tmp/e.blkid"; printf '/dev/sdd\n' >"$tmp/e.mounts"
  run_case "$tmp/e.lsblk" "$tmp/e.blkid" "$tmp/e.mounts"
  expect_cand "5 root di seluruh disk tidak diusulkan" -

  # Kasus 6: dua disk kosong (60 GB & 100 GB) + disk 0,8 GB -> pilih terbesar
  cat >"$tmp/f.lsblk" <<'EOF'
NAME="sda" SIZE="21474836480" TYPE="disk" FSTYPE="" MOUNTPOINT=""
NAME="sda1" SIZE="21474836480" TYPE="part" FSTYPE="ext4" MOUNTPOINT="/"
NAME="sdb" SIZE="64424509440" TYPE="disk" FSTYPE="" MOUNTPOINT=""
NAME="sdc" SIZE="107374182400" TYPE="disk" FSTYPE="" MOUNTPOINT=""
NAME="sdd" SIZE="858993459" TYPE="disk" FSTYPE="" MOUNTPOINT=""
EOF
  : >"$tmp/f.blkid"; printf '/dev/sda1\n' >"$tmp/f.mounts"
  run_case "$tmp/f.lsblk" "$tmp/f.blkid" "$tmp/f.mounts"
  expect_cand "6 pilih disk kosong terbesar" sdc

  echo
  if [[ $fails -eq 0 ]]; then echo "SEMUA SELF-TEST LULUS (${total}/${total})"; exit 0
  else echo "${fails} dari ${total} self-test GAGAL"; exit 1; fi
fi

# ------------------------------------------------------------------ 0. identitas
say "0/5 Identitas sistem (bahan Bukti 1A)"
hostnamectl 2>/dev/null | sed -n '1,6p' || hostname
( . /etc/os-release 2>/dev/null && echo "OS      : $PRETTY_NAME" ) || true
echo "kernel  : $(uname -r)"
echo "waktu   : $(date -Is)  ($(date +%Z))"
if [[ -r /proc/meminfo ]]; then
  awk '/MemTotal/{printf "RAM     : %.1f GiB\n", $2/1048576}' /proc/meminfo
fi
echo "vCPU    : $(nproc 2>/dev/null || echo '?')"
echo "laporan : $REPORT"

# ----------------------------------------------------- 1. kelayakan OS installer
say "1/5 Dukungan installer untuk rilis OS ini"
OS_VER=""; OS_NAME=""
if [[ -r /etc/os-release ]]; then
  OS_NAME=$(. /etc/os-release && echo "${ID:-}")
  OS_VER=$(. /etc/os-release && echo "${VERSION_ID:-}")
fi
info "Terdeteksi: ${OS_NAME:-?} ${OS_VER:-?}"

SUPPORT_49="16 18 20 22 24"; SUPPORT_414="16 18 20 22 24 26"
SUPPORTED="tidak diketahui"
case "$OS_NAME" in
  ubuntu)
    major="${OS_VER%%.*}"
    for v in $SUPPORT_414; do [[ "$major" == "$v" ]] && SUPPORTED="4.14 ya / 4.9 $([[ " $SUPPORT_49 " == *" $major "* ]] && echo ya || echo 'TIDAK')"; done
    ;;
esac
info "Dukungan: $SUPPORTED (daftar diambil dari fungsi check_dist pada skrip installer resmi)"
case "$OS_NAME:$OS_VER" in
  ubuntu:26*) WAZUH_VERSION=4.14
    ok "Ubuntu 26.04 baru didukung mulai Wazuh 4.14 (4.9 hanya sampai 24.04) -> pakai 4.14" ;;
  ubuntu:24*|ubuntu:22*|ubuntu:20*) ok "rilis OS termasuk daftar yang didukung" ;;
  *) warn "rilis OS di luar daftar resmi: installer hanya memberi peringatan, bukan berhenti" ;;
esac

# ------------------------------------------------------------- 2. jaringan & DNS
say "2/5 Jaringan, gateway, DNS"
ip -br addr 2>/dev/null || true
GW=$(ip -4 route show default 2>/dev/null | awk '{print $3; exit}')
if [[ -z "${GW:-}" ]]; then
  bad "tidak ada rute default -> VM belum punya IP statis. Set dulu 10.10.11.10/24 gw 10.10.11.1."
else
  ok "gateway default: $GW"
  [[ "$GW" == "10.10.11.1" ]] || warn "gateway '$GW' bukan fw-core (10.10.11.1)"
fi
if ip -4 -o addr show scope global 2>/dev/null | awk '{print $4}' | grep -q "^${EXPECTED_NET}"; then
  ok "ada alamat di Zona SOC (${EXPECTED_NET}0/24)"
else
  warn "tidak ada alamat ${EXPECTED_NET}0/24 — zona SOC wajib IP statis (tidak ada DHCP)"
fi
if getent hosts packages.wazuh.com >/dev/null 2>&1; then
  ok "DNS packages.wazuh.com -> $(getent hosts packages.wazuh.com | awk '{print $1; exit}')"
else
  bad "DNS gagal. Set DNS ke 10.10.11.1 (Unbound di fw-core), lalu ulangi."
fi
if curl -sSI --max-time 15 "https://packages.wazuh.com/${WAZUH_VERSION}/wazuh-install.sh" 2>/dev/null | sed -n '1p' | grep -q '200'; then
  ok "packages.wazuh.com/${WAZUH_VERSION}/wazuh-install.sh dapat diunduh (HTTP 200)"
else
  warn "paket installer ${WAZUH_VERSION} tidak merespons — cek NAT/rute fw-core"
fi

# ------------------------------------------------------------------ 3. disk
say "3/5 Analisis ruang untuk ${MOUNT_POINT}"
if [[ -d "$MOUNT_POINT" ]] && mountpoint -q "$MOUNT_POINT" 2>/dev/null; then
  ok "${MOUNT_POINT} sudah berupa mount terpisah"
fi
if [[ -d "$MOUNT_POINT" ]]; then
  df -hT / /var "$MOUNT_POINT" 2>/dev/null | awk 'NR==1 || !seen[$1]++' | sed -n '1,5p'
else
  df -hT / /var 2>/dev/null | awk 'NR==1 || !seen[$1]++' | sed -n '1,4p'
fi
FREE_GB=$(df -BG --output=avail /var 2>/dev/null | tail -1 | tr -dc '0-9' || true)
info "Kosong pada filesystem /var: ${FREE_GB:-?} GB (batas lab: ${MIN_FREE_GB} GB)"

load_disks
echo
printf '  %-12s %-10s %-8s %s\n' DISK UKURAN TIPE ANAK
for n in "${!TYPE_OF[@]}"; do
  [[ "${TYPE_OF[$n]}" == "disk" ]] || continue
  printf '  %-12s %-10s %-8s %s\n' "/dev/$n" "$(gb "${SIZE_OF[$n]}") GB" "${TYPE_OF[$n]}" "${CHILDREN[$n]:-<kosong, tanpa partisi>}"
done | sort

LVM_FREE=""
if command -v vgs >/dev/null 2>&1; then
  LVM_FREE=$(vgs --noheadings -o vg_name,vg_free 2>/dev/null | awk '{print $1"="$2}' | paste -sd' ' - || true)
  [[ -n "$LVM_FREE" ]] && info "LVM terdeteksi: $LVM_FREE (ruang bebas bisa diperluas dengan lvextend -r)"
else
  if lsblk_p | grep -q 'TYPE="lvm"'; then
    warn "sistem memakai LVM tetapi paket lvm2 belum terpasang — inilah sebab 'vgs: command not found'. Bukan berarti VM tanpa LVM."
    info "  Pasang: sudo apt update && sudo apt install -y lvm2 ; lalu: sudo vgs ; sudo lvs"
  else
    info "tidak ada LVM (paket lvm2 juga tidak ada) — 'vgs: command not found' normal di sistem non-LVM"
  fi
fi

CAND=$(find_candidate || true)
if [[ -n "${DATA_DISK:-}" ]]; then CAND="${DATA_DISK#/dev/}"; fi

if [[ -n "$CAND" ]]; then
  ok "kandidat disk data: /dev/$CAND ($(gb "${SIZE_OF[$CAND]}") GB, kosong)"
elif [[ -n "${LVM_FREE:-}" ]]; then
  warn "tidak ada disk kosong; ruang bisa diambil dari LVM: sudo lvextend -r -L +40G <lv>"
elif [[ "${FREE_GB:-0}" -ge "$MIN_FREE_GB" ]]; then
  ok "tidak ada disk kosong, tetapi /var sudah punya ${FREE_GB} GB bebas (≥ ${MIN_FREE_GB} GB)"
  info "disk data tambahan tidak perlu — langsung lanjut ke 10-install-wazuh-aio.sh"
else
  warn "tidak ada disk kosong dan tidak ada ruang LVM."
  info "Tambahkan disk di VMware: VM -> Settings -> Add -> Hard Disk -> 60 GB -> OK,"
  info "lalu nyalakan VM dan jalankan ulang skrip ini."
fi

# ------------------------------------------------------- 4. siapkan disk data
if [[ $APPLY -eq 1 ]]; then
  say "4/5 Menyiapkan /dev/${CAND:-<tidak ada>} sebagai ${MOUNT_POINT}"
  [[ -n "$CAND" ]] || { bad "--apply diminta tetapi tidak ada disk kosong yang aman."; exit 3; }
  dev="/dev/$CAND"

  # Pengaman berlapis: tolak bila ada partisi, signature, atau dipakai sistem.
  if lsblk_p | grep -q "^NAME=\"${CAND}[0-9p]"; then bad "$dev punya partisi — dibatalkan."; exit 3; fi
  if [[ -n "$(blkid -p "$dev" 2>/dev/null || true)" ]]; then bad "$dev punya signature filesystem/LVM — dibatalkan."; exit 3; fi
  if findmnt -S "$dev" >/dev/null 2>&1; then bad "$dev sedang dipakai — dibatalkan."; exit 3; fi

  if [[ $ASSUME_YES -ne 1 ]]; then
    read -r -p "Ketik nama disk (${CAND}) untuk memformat $dev sebagai ext4: " jawab
    [[ "$jawab" == "$CAND" ]] || { bad "tidak cocok — dibatalkan."; exit 3; }
  fi

  command -v parted >/dev/null 2>&1 || { info "memasang parted..."; apt-get update -qq && apt-get install -y parted; }
  parted -s "$dev" mklabel gpt mkpart primary ext4 0% 100%
  partprobe "$dev" 2>/dev/null || true; sleep 2
  part="${dev}1"; [[ -b "$part" ]] || part="${dev}p1"
  [[ -b "$part" ]] || { bad "partisi baru tidak muncul ($part)"; exit 3; }
  mkfs.ext4 -F -L wazuh-data "$part"
  mkdir -p "$MOUNT_POINT"
  uuid=$(blkid -s UUID -o value "$part")
  if ! grep -q "UUID=${uuid}" /etc/fstab; then
    printf 'UUID=%s %s ext4 defaults,noatime 0 2\n' "$uuid" "$MOUNT_POINT" >>/etc/fstab
  fi
  mount "$MOUNT_POINT" 2>/dev/null || mount -a
  systemctl daemon-reload 2>/dev/null || true
  ok "terpasang: $(findmnt -no SOURCE,TARGET,FSTYPE,SIZE "$MOUNT_POINT" | tr -s ' ')"
  id -u wazuh-indexer >/dev/null 2>&1 && chown -R wazuh-indexer:wazuh-indexer "$MOUNT_POINT" && info "kepemilikan diserahkan ke wazuh-indexer"
else
  say "4/5 Mode periksa saja (tidak ada perubahan disk)"
  [[ -n "$CAND" ]] && info "Untuk menyiapkan /dev/$CAND sekarang: sudo bash $0 --apply --yes"
fi

# -------------------------------------------------------------- 5. kesimpulan
say "5/5 Kesimpulan"
FREE_NOW=$(df -BG --output=avail /var 2>/dev/null | tail -1 | tr -dc '0-9' || echo 0)
if [[ -d "$MOUNT_POINT" ]] && mountpoint -q "$MOUNT_POINT" 2>/dev/null; then
  FREE_NOW=$(df -BG --output=avail "$MOUNT_POINT" | tail -1 | tr -dc '0-9')
fi
if [[ "${FREE_NOW:-0}" -ge "$MIN_FREE_GB" ]]; then
  ok "ruang siap (${FREE_NOW} GB) — lanjut: sudo bash 10-install-wazuh-aio.sh"
else
  warn "ruang masih ${FREE_NOW} GB (< ${MIN_FREE_GB} GB). Pilih LVM (lvextend) atau tambah disk 60 GB."
fi
cat <<EOF

Urutan lengkap setelah skrip ini:
$(if [[ -n "$CAND" ]]; then printf '  sudo bash 05-preflight.sh --apply --yes     # siapkan /dev/%s sebagai %s\n' "$CAND" "$MOUNT_POINT"; else printf '  (tidak ada disk data yang perlu disiapkan — lewati --apply)\n'; fi)
  sudo bash 10-install-wazuh-aio.sh           # WAZUH_VERSION=${WAZUH_VERSION}
  sudo bash 20-verify-wazuh.sh                # Bukti 2A -> /root/js-05-evidence.txt
  sudo bash 30-first-alert-test.sh 3          # Bukti 3  -> /root/js-05-alert-test.txt
  sudo bash 25-bukti-offline.sh               # 11 nilai kolom [isi] (tanpa internet)

Bukti 1A sudah tertulis di: ${REPORT}
EOF
