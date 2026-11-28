# Pembayaran SRS STORE

Checkout baru tidak meminta unggah bukti. Saat ini tidak ada gateway pembayaran nyata yang terintegrasi. Dengan konfigurasi bawaan, hanya COD yang tersedia. Status bayar COD tetap `pending` sampai penjual/kurir memproses pengiriman dan kurir yang ditugaskan atau admin mencatat barang sebagai diterima.

## Kontrak checkout dan demo

- `GET /api/payment-methods` bisa diakses tanpa login dan mengembalikan array JSON, bukan objek `items`. Saat demo nonaktif: `[{"id":"qris","enabled":false},{"id":"card","enabled":false},{"id":"retail","enabled":false},{"id":"cod","enabled":true}]`. `card` berarti kartu debit/kredit; `retail` berarti bayar di gerai mitra.
- `POST /api/checkout` menerima `payment_method`: `qris`, `card`, `retail`, atau `cod` (default `cod`). Metode yang tidak tersedia ditolak dengan HTTP 422 sebelum keranjang atau stok berubah. Server menghitung dan menyimpan subtotal dari harga katalog dan jumlah dalam keranjang.
- Atur `STORE_DEMO_PAYMENTS=true` hanya pada instalasi uji dengan data terpisah. Ketiga metode prabayar kemudian muncul sebagai aktif. `GET /api/health` melaporkan flag `demo_payments`. Jangan tampilkan simulasi sebagai pembayaran sungguhan: aplikasi ini tidak membuat kode QR/kode bayar yang dapat digunakan dan tidak meminta nomor kartu atau CVV.
- Pesanan demo disimpan sebagai `payment_is_demo: true`, `payment_status: "pending"`, `status: "awaiting_payment"`. Pemilik yang login dapat menggunakan `POST /api/orders/{order_id}/pay` dengan `{"paid":true}` untuk **simulasi**. Endpoint ini hanya berlaku untuk pesanan demo saat flag aktif; transaksi dibukukan sebagai `paid`/`approved` dengan satu event demo meski permintaan diulang. Label `payment_is_demo` tetap tersimpan ketika flag dimatikan, dan laporan PDF/Excel menandai status pesanan tersebut dengan `DEMO`. Jangan kirim barang nyata atau anggap pesanan demo sebagai pendapatan.
- Untuk prabayar, pesanan yang ditugaskan admin terlihat di `GET /api/work/orders` milik penjual setelah lunas. Ini pembaruan dashboard, bukan pesan/push notification. COD yang ditugaskan terlihat sebelum pembayaran.

## Kompatibilitas dan pembayaran nyata

Transfer bank, virtual account, dan e-wallet bukan pilihan checkout baru. Pesanan transfer lama tetap memakai endpoint bukti privat dan review admin bila belum selesai. Pesanan virtual account dan e-wallet dari sistem sebelumnya adalah simulasi, sehingga migrasi menandainya sebagai demo.

Untuk mengaktifkan pembayaran nyata, merchant perlu gateway yang mendukung QRIS, debit/kredit, dan jaringan gerai di Indonesia. Gunakan checkout yang dihosting gateway dan buat transaksi dari ID pesanan serta nominal IDR yang tersimpan di server. Tandai lunas hanya setelah notifikasi server yang terautentikasi atau pengecekan langsung ke API provider memastikan ID transaksi/pesanan, merchant, nominal, mata uang, dan status settlement yang sesuai. Simpan ID transaksi provider dan terapkan perubahan status secara atomik dan idempoten; abaikan callback duplikat dan jangan biarkan callback terlambat menimpa status akhir. Redirect browser, klaim pelanggan, endpoint demo, dan tangkapan layar bukan konfirmasi provider. Sediakan alur kedaluwarsa dan pelepasan stok untuk pesanan prabayar yang tidak selesai sebelum membuka gateway untuk produksi.
