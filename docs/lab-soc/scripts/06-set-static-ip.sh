#!/usr/bin/env bash
# 06-set-static-ip.sh — beri VM zona SOC IP statis tanpa menebak nama koneksi.
#
#   sudo bash 06-set-static-ip.sh              # deteksi antarmuka, tulis netplan, terapkan
#   sudo bash 06-set-static-ip.sh --dry-run    # hanya cetak YAML yang akan ditulis
#   sudo bash 06-set-static-ip.sh --iface ens33 --ip 10.10.11.10/24
#
# Ditulis karena di instalasi baru `nmcli` menolak nama "Wired connection 1" dan
# koneksinya justru bernama `netplan-ens33`. Netplan adalah sumber kebenarannya.
set -u
set -o pipefail

IPADDR="${IPADDR:-10.10.11.10/24}"
GW="${GW:-10.10.11.1}"
DNS="${DNS:-10.10.11.1}"
IFACE_ARG=""
DRY=0
FILE=/etc/netplan/50-soc-siem.yaml

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) DRY=1; shift ;;
    --iface)   IFACE_ARG="${2:-}"; shift 2 ;;
    --ip)      IPADDR="${2:-}"; shift 2 ;;
    --gw)      GW="${2:-}"; shift 2 ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) echo "argumen tidak dikenal: $1" >&2; exit 2 ;;
  esac
done

say() { printf '\n== %s\n' "$*"; }
ok()  { printf '  OK      %s\n' "$*"; }
warn(){ printf '  PERIKSA %s\n' "$*"; }
bad() { printf '  GAGAL   %s\n' "$*"; }

# ---------------------------------------------------------------- 0. live session
if [[ -d /rofs || -e /cdrom/.disk/info ]]; then
  bad "ini sesi LIVE installer (prompt ubuntu@ubuntu) — perubahan hilang setelah reboot."
  echo "          Selesaikan instalasi Ubuntu dulu, baru jalankan skrip ini di sistem terpasang."
  [[ ${FORCE:-0} -eq 1 ]] || exit 4
fi

# ---------------------------------------------------------------- 1. antarmuka
say "1/4 Menentukan antarmuka"
IFACE="$IFACE_ARG"
if [[ -z "$IFACE" ]]; then
  IFACE=$(ip -4 route show default 2>/dev/null | awk '{print $5; exit}')
fi
if [[ -z "$IFACE" ]]; then
  IFACE=$(ip -br link 2>/dev/null | awk '$1!="lo"{print $1; exit}')
fi
if [[ -z "$IFACE" ]]; then
  bad "tidak menemukan antarmuka jaringan (selain lo)."
  exit 3
fi
ok "antarmuka: $IFACE ($(cat "/sys/class/net/$IFACE/address" 2>/dev/null || echo '?'))"
ip -br addr show "$IFACE" 2>/dev/null | sed 's/^/          /'

# ---------------------------------------------------------------- 2. tulis YAML
say "2/4 Menulis $FILE"
YAML=$(cat <<EOF
network:
  version: 2
  ethernets:
    $IFACE:
      renderer: NetworkManager
      dhcp4: false
      dhcp6: false
      addresses: [$IPADDR]
      routes:
        - to: default
          via: $GW
      nameservers:
        addresses: [$DNS]
EOF
)
if [[ $DRY -eq 1 ]]; then
  echo "$YAML"
  echo
  warn "--dry-run: tidak ada yang ditulis."
  exit 0
fi
[[ $(id -u) -eq 0 ]] || { bad "jalankan dengan sudo."; exit 3; }

if [[ -f "$FILE" ]] && ! grep -q "soc-siem" "$FILE"; then
  BAK="$FILE.bak-$(date +%Y%m%d-%H%M%S)"
  cp -a "$FILE" "$BAK" && ok "berkas lama disimpan: $BAK"
fi
mkdir -p /etc/netplan
printf '%s\n' "# IP statis Zona SOC (VMnet11) — dibuat 06-set-static-ip.sh" "$YAML" > "$FILE"
chmod 600 "$FILE"
ok "ditulis: $FILE"
sed 's/^/          /' "$FILE"

# ---------------------------------------------------------------- 3. terapkan
say "3/4 netplan apply"
if ! command -v netplan >/dev/null 2>&1; then
  bad "netplan tidak ada di sistem ini — set IP lewat nmcli/NetworkManager."
  exit 5
fi
if netplan apply 2>&1 | sed 's/^/          /'; then
  ok "netplan apply selesai"
else
  bad "netplan apply gagal — baca pesan di atas (YAML salah indentasi?)"
  exit 6
fi
sleep 2

# ---------------------------------------------------------------- 4. verifikasi
say "4/4 Verifikasi"
ip -br addr show "$IFACE" | sed 's/^/          /'
if systemctl is-active --quiet NetworkManager 2>/dev/null; then
  ok "NetworkManager aktif (renderer YAML ini: NetworkManager)"
  nmcli -t -f DEVICE,STATE,CONNECTION device status 2>/dev/null | sed 's/^/          /'
else
  warn "NetworkManager tidak aktif — kalau IP tetap kosong, ganti renderer ke networkd dan 'systemctl enable --now systemd-networkd'"
fi
if [[ -f /etc/netplan/00-installer-config.yaml ]] && grep -q "$IFACE" /etc/netplan/00-installer-config.yaml; then
  warn "/etc/netplan/00-installer-config.yaml juga menyebut $IFACE (bawaan installer) — berkas 50 ini menang pada kunci yang sama, jadi tidak perlu dihapus"
fi
ROUTE=$(ip -4 route show default)
[[ -n "$ROUTE" ]] && ok "rute default: $ROUTE" || warn "belum ada rute default (gateway $GW belum menjawab)"
if ping -c2 -W2 "$GW" >/dev/null 2>&1; then
  ok "gateway $GW menjawab ping"
else
  warn "ping $GW gagal — nyalakan VM fw-core (OPNsense) dulu; tanpa itu tidak ada WAN"
fi
if getent hosts packages.wazuh.com >/dev/null 2>&1; then
  ok "DNS jalan: $(getent hosts packages.wazuh.com | head -1)"
else
  warn "DNS belum jalan — cek Unbound/resolver di fw-core"
fi

cat <<EOF

Selesai. Bila rute + DNS sudah OK, lanjut:
  sudo bash 05-preflight.sh
  sudo bash 10-install-wazuh-aio.sh
EOF