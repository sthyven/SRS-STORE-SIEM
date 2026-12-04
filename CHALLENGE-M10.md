# CHALLENGE-M10 — Pipeline Siap Produksi

Dokumen ini menjelaskan empat perubahan tambahan pada pipeline CI/CD SRS Store
(`ci.yml`) sebagai penyelesaian Challenge JS-DVO-10.

## 1. Action dikunci pada commit SHA lengkap

Seluruh `uses:` pada `.github/workflows/ci.yml` kini menunjuk commit SHA 40 karakter,
dengan versi tag ditulis sebagai komentar. Tag Git bersifat *mutable* sehingga pemilik
repository (atau penyerang yang membajak akun pemelihara) dapat mengarahkan ulang `@v7`
ke kode berbahaya; commit SHA bersifat *immutable*.

| Action | Versi | Commit SHA |
|---|---|---|
| actions/checkout | v7.0.1 | 3d3c42e5aac5ba805825da76410c181273ba90b1 |
| actions/setup-python | v7.1.0 | 6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 |
| actions/upload-artifact | v7.0.2 | cf430e030ddbb5b0abf93d22962f4752f3646cd9 |
| actions/download-artifact | v8.0.2 | 9000827ccba6bdab643e8b6fd33ac0654aef8333 |
| docker/login-action | v4.8.0 | 8aa5831fb8d48d8f76594c7ddde61ae58019f550 |
| docker/metadata-action | v6.2.0 | dc802804100637a589fabce1cb79ff13a1411302 |

Verifikasi: `actionlint .github/workflows/ci.yml` → tidak ada temuan.

## 2. Dependabot untuk pembaruan action

`.github/dependabot.yml` memeriksa ekosistem `github-actions` setiap minggu. Dependabot
membuka pull request yang menaikkan SHA beserta komentar versinya, sehingga keamanan
*pinning* tidak berubah menjadi action yang usang.

## 3. Environment `production` dengan required reviewer

Job `promote-production` berjalan hanya pada push tag `v*` (rilis), memakai
`environment: production` yang dikonfigurasi dengan *required reviewers* akun pemilik
repository. Tanpa persetujuan manual, deployment menunggu dan image `production` tidak
pernah dipromosikan. Promosi menyalin manifest tag versi rilis (`1.1.0`) ke tag
`production` dengan `docker buildx imagetools create`, jadi tidak ada build ulang.

## 4. Pipeline terjadwal

Trigger `schedule` menjalankan pipeline setiap Senin 06.00 WIB (`0 23 * * 0` UTC),
sehingga kerusakan akibat perubahan dependensi eksternal terdeteksi meskipun tidak ada
commit baru.

## Bukti

- Pull request: lihat riwayat PR repository (branch `feat/challenge-m10`).
- Halaman persetujuan deployment: Actions → run tag `v1.1.0` → `promote-production`
  (menunggu persetujuan pada environment `production`).
- Dependabot: `.github/dependabot.yml` aktif; pull request Dependabot pertama muncul pada
  jadwal mingguan berikutnya.
