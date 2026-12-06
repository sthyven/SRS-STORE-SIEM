# Mengaktifkan "Masuk dengan Google"

Tombol Google sengaja **nonaktif** selama `GOOGLE_CLIENT_ID` dan `GOOGLE_CLIENT_SECRET` kosong. Tanpa dua nilai itu aplikasi tidak punya identitas OAuth, jadi ia menolak memulai alur (fail closed) alih-alih menampilkan tombol yang pasti gagal.

Kredensial ini hanya bisa dibuat dari akun Google pemilik proyek — tidak bisa dibuat dari dalam aplikasi.

## 1. Buat OAuth client

1. Buka <https://console.cloud.google.com/> → buat/ pilih project.
2. **APIs & Services → OAuth consent screen**
   - User type: **External**
   - Isi nama aplikasi (mis. `Umbrella Store`) dan email dukungan.
   - Selama status **Testing**, tambahkan akun Google kamu di **Test users**, kalau tidak akan muncul `access_denied`.
3. **APIs & Services → Credentials → Create credentials → OAuth client ID**
   - Application type: **Web application**
   - **Authorized redirect URIs** — harus sama persis, termasuk skema dan port:

     ```text
     http://localhost:8001/api/auth/google/callback
     ```

     Kalau kamu membuka toko lewat `http://127.0.0.1:8001`, daftarkan juga versi itu, atau selalu buka lewat `localhost`.
4. Salin **Client ID** dan **Client secret**.

## 2. Isi `.env` (jangan lewat chat)

```text
GOOGLE_CLIENT_ID=xxxxxxxx.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=xxxxxxxxxxxxxxxx
STORE_PUBLIC_ORIGIN=http://localhost:8001
```

`STORE_PUBLIC_ORIGIN` menentukan redirect URI yang dikirim ke Google. Wajib `https` bila bukan `localhost`/`127.0.0.1`, karena cookie alur OAuth memakai `Secure`.

## 3. Terapkan

```powershell
docker compose up -d --build --force-recreate storefront
```

## 4. Periksa

```powershell
curl http://127.0.0.1:8001/api/auth/providers
```

Harus muncul `{"google":true,"smtp":...}`. Lalu buka **Masuk** — tombol Google tidak lagi bertanda "belum aktif" dan mengarah ke halaman akun Google.

Kalau masih gagal, gejalanya:

| Gejala | Penyebab |
|---|---|
| `redirect_uri_mismatch` | URI di Google Console berbeda dengan `STORE_PUBLIC_ORIGIN` + `/api/auth/google/callback`, atau kamu membuka `127.0.0.1` padahal yang didaftarkan `localhost` |
| `access_denied` | Akun belum ditambahkan sebagai **Test user** saat consent screen masih *Testing* |
| Kembali ke toko lalu muncul "Masuk lewat Google belum berhasil" | `state`/`nonce` tidak cocok, kode kedaluwarsa, atau `id_token` tidak lolos verifikasi; lihat event `google_login_failed` di `store-security.log` |
| `{"google":false}` setelah mengisi `.env` | Container belum dibuat ulang, atau nilai masih kosong/kutip salah |

Catatan keamanan: akun Google baru selalu dibuat sebagai **customer**. Email yang sudah terdaftar di toko **tidak** dihubungkan otomatis, supaya akun tidak bisa diambil alih hanya karena emailnya sama. Sesi diserahkan lewat cookie HttpOnly sekali pakai berumur 60 detik — token tidak pernah muncul di URL.