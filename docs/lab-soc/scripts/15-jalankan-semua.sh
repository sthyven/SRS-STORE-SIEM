#!/usr/bin/env bash
# 15-jalankan-semua.sh — Fase 2 JS-05 dalam satu tarikan.
#
# Pakai (di VM, sesudah netplan §2 benar dan fw-core menyala):
#   sudo bash -c 'curl -fsSL https://raw.githubusercontent.com/sthyven/SRS-STORE-SIEM/main/docs/lab-soc/scripts/15-jalankan-semua.sh -o /root/15.sh && bash /root/15.sh'
#
# Urutan: 05-preflight (periksa saja) -> 10-install-wazuh-aio (15-25 mnt)
#         -> 20-verify-wazuh -> 30-first-alert-test 3 -> 25-bukti-offline
#         -> 40-isi-laporan (cetak 11 nilai lembar laporan)
# Log   : /root/js05/jalankan.log ; tiap langkah juga menulis /root/js-05-*.txt
# Sifat : berhenti (exit 1) kalau 05 atau 10 gagal; langkah bukti yang gagal
#         hanya dicatat lalu dilanjutkan supaya nilai yang sudah ada tetap dicetak.
set -uo pipefail

BASE="${JS05_BASE:-https://raw.githubusercontent.com/sthyven/SRS-STORE-SIEM/main/docs/lab-soc/scripts}"
WORK="${JS05_WORK:-/root/js05}"
FILES="05-preflight.sh 10-install-wazuh-aio.sh 20-verify-wazuh.sh 30-first-alert-test.sh 25-bukti-offline.sh 40-isi-laporan.sh"

[[ ${EUID:-$(id -u)} -eq 0 ]] || { echo "jalankan sebagai root (sudo)"; exit 1; }
mkdir -p "$WORK" && cd "$WORK" || exit 1

LOG="$WORK/jalankan.log"
exec > >(tee -a "$LOG") 2>&1

echo "===== JS-05 Fase 2 — $(date -Is) ====="

# Gate jaringan: tanpa ini tidak ada gunanya mengunduh apa pun.
echo "== gate jaringan (packages.wazuh.com) =="
if ! curl -fsS -o /dev/null --max-time 20 https://packages.wazuh.com/; then
  echo "GAGAL: packages.wazuh.com tak terjangkau. Perbaiki netplan (langkah 1) lalu jalankan lagi."
  echo "Baris: $(ip -4 route show default 2>/dev/null || true)"
  exit 1
fi
echo "  lolos: ada rute + internet."

echo "== unduh skrip =="
for f in $FILES; do
  curl -fsSLO "$BASE/$f" || { echo "GAGAL mengunduh: $f"; exit 1; }
done
echo "  tersimpan di $WORK: $FILES"

step() {   # step <skrip> [argumen...]
  echo
  echo "########## $(date +%H:%M:%S) — $* ##########"
  bash "$@"
  local rc=$?
  echo "---------- selesai rc=$rc: $* ----------"
  return $rc
}

step 05-preflight.sh || { echo "BERHENTI: 05-preflight.sh gagal — perbaiki dulu."; exit 1; }
step 10-install-wazuh-aio.sh || { echo "BERHENTI: 10-install-wazuh-aio.sh gagal — lihat /root/js-05-install-*.log"; exit 1; }
step 20-verify-wazuh.sh            || echo "CATATAN: 20-verify-wazuh.sh rc!=0 — lanjut."
step 30-first-alert-test.sh 3      || echo "CATATAN: 30-first-alert-test.sh rc!=0 — lanjut."
step 25-bukti-offline.sh           || echo "CATATAN: 25-bukti-offline.sh rc!=0 — lanjut."
step 40-isi-laporan.sh             || echo "CATATAN: 40-isi-laporan.sh rc!=0 — lanjut."

echo
echo "===== NILAI UNTUK LEMBAR LAPORAN (11 kolom) ====="
if [[ -f /root/js-05-laporan-isi.txt ]]; then
  cat /root/js-05-laporan-isi.txt
  cp -f /root/js-05-laporan-isi.txt "$WORK/LAPORAN-ISI.txt" && echo "(salinan: $WORK/LAPORAN-ISI.txt)"
else
  echo "(belum ada /root/js-05-laporan-isi.txt — lihat $LOG)"
fi
echo "===== selesai $(date -Is) ====="
