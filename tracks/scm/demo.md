# Panduan demo lokal SCM

Panduan ini menjalankan skenario demo SCM (spec bagian 11) dari basis data kosong: langkah 5 (permintaan barang otomatis dari tiket), langkah 7 (pengeluaran ke teknisi), langkah 9 (laporan pemakaian), dan skenario gagal 1 (stok ONT habis sampai barang datang). CRM tidak perlu jalan: event tiket dikirim dengan `tools/send_fixture.py`. Finance diganti mock.

Tes otomatis untuk alur yang sama ada di `services/scm-api/tests/e2e/`.

## 0. Prasyarat

- Docker dengan Compose, Python 3, Git Bash (perintah di bawah memakai sintaks bash).
- Dari akar repo, sekali saja:

```bash
tools/setup-env.sh                       # membuat .env dengan JWT_SECRET dan HMAC_WEBHOOK_SECRET
pip install -r tools/requirements.txt
```

## 1. Jalankan layanan

```bash
docker compose down -v                   # hanya bila basis data lama masih ada; mulai dari seed bersih
FINANCE_API_URL_INTERNAL=http://mock-finance:4010 \
  docker compose --profile mock up -d --build mysql hrm-api scm-api scm-web mock-finance
set -a; . ./.env; set +a                 # HMAC_WEBHOOK_SECRET untuk send_fixture.py
```

Tunggu sampai `curl -s localhost:8003/health` menjawab `200`. `hrm-api` diperlukan untuk login, `mock-finance` untuk cek anggaran.

Buka `http://localhost:3003`, login `scm.manager@telconusa.id` / `telconusa123` (SCM_MANAGER, EMP-0020).

## 2. Langkah 5: tiket baru membuat permintaan barang

```bash
python tools/send_fixture.py ticket.created --to http://localhost:8003
python tools/send_fixture.py ticket.assigned --to http://localhost:8003
```

Keduanya menjawab `{"status":"processed",...}`.

Di `scm-web`, menu **Permintaan Barang**: muncul `SR-2026-000001` untuk `TKT-000001`, kota BDG, status `READY_TO_ISSUE`. Buka barisnya: teknisi `EMP-0042`, barang ONT-01 1 unit dan CBL-FO 50 meter sudah direservasi.

## 3. Langkah 7: gudang mengeluarkan barang ke teknisi

Di detail `SR-2026-000001`, klik **Keluarkan**, lalu **Keluarkan ke teknisi**.

Hasil: status `ISSUED` dengan tanda "return pending: laporan teknisi belum masuk". Untuk melihat ONT yang keluar, buka menu **Aset ONT**, isi filter **Teknisi** `EMP-0042`: satu unit berstatus `WITH_TECHNICIAN` dengan permintaan `SR-2026-000001`. Catat nomor serinya (pada basis data bersih `SN-ONT-2026-000001`).

## 4. Langkah 9: teknisi melapor pemakaian

Fixture contoh memakai nomor seri yang tetap, jadi salin dan sesuaikan dulu:

```bash
mkdir -p demo-fixtures/laporan
cp contracts/examples/events/ticket.items_reported.json demo-fixtures/laporan/
```

Di `demo-fixtures/laporan/ticket.items_reported.json` ubah `serial_numbers_installed` menjadi nomor seri dari langkah 3. Pastikan `stock_request_no` sama dengan permintaan di langkah 2 (`SR-2026-000001`). Lalu kirim:

```bash
python tools/send_fixture.py ticket.items_reported --to http://localhost:8003 --fixture-dir demo-fixtures/laporan
```

Hasil di `scm-web`:

- **Permintaan Barang** › `SR-2026-000001`: status `RETURNED`, tanpa selisih; ONT terpakai 1, CBL-FO terpakai 30 dan kembali 20.
- **Aset ONT** › nomor seri tadi: status `INSTALLED`, tiket terpasang `TKT-000001`; riwayatnya `IN_STOCK → RESERVED → WITH_TECHNICIAN → INSTALLED`.
- **Stok**: ONT-01 WH-BDG fisik 19 (seed 20), CBL-FO WH-BDG berkurang 30.

`demo-fixtures/` hanya bahan demo; jangan di-commit.

## 5. Skenario gagal 1: stok ONT habis sampai barang datang

Siapkan dua tiket: satu "penahan" yang mereservasi seluruh ONT Bandung, satu tiket baru yang kehabisan.

```bash
mkdir -p demo-fixtures/penahan demo-fixtures/stok-habis
cp contracts/examples/events/ticket.created.json demo-fixtures/penahan/
cp contracts/examples/events/ticket.created.json demo-fixtures/stok-habis/
```

- `demo-fixtures/penahan/ticket.created.json`: ganti `ticket_code` dan `correlation_id` menjadi `TKT-000900`; `required_items` menjadi satu baris `{"item_sku": "ONT-01", "qty": 19, "unit": "UNIT"}`. Angka 19 = kolom **Tersedia** ONT-01 WH-BDG di menu **Stok**; sesuaikan bila berbeda.
- `demo-fixtures/stok-habis/ticket.created.json`: ganti `ticket_code` dan `correlation_id` menjadi `TKT-000911`; barang tetap 1 ONT-01 + 50 m CBL-FO.

```bash
python tools/send_fixture.py ticket.created --to http://localhost:8003 --fixture-dir demo-fixtures/penahan
python tools/send_fixture.py ticket.created --to http://localhost:8003 --fixture-dir demo-fixtures/stok-habis
```

1. **Permintaan Barang**: `TKT-000900` `READY_TO_ISSUE`, `TKT-000911` `PENDING_STOCK` dengan nomor permintaan pembelian terisi.
2. **Pengadaan** › Permintaan pembelian: PR sumber `STOCK_REQUEST` untuk permintaan `TKT-000911`, mula-mula `PENDING_BUDGET` ("menunggu Finance"). Cek anggaran berjalan otomatis tiap 30 detik; klik **Muat ulang** sampai `BUDGET_OK`. PR sumber `LOW_STOCK` (Rp7.000.000) ikut muncul karena ONT turun di bawah ROP; abaikan untuk demo ini.
3. **Buat PO dari PR.** Pembuat PO tidak boleh menyetujui PO-nya sendiri, dan seed HRM hanya punya satu akun SCM. Sampai HRM menambah akun pengadaan (lihat Catatan), buat PO sebagai `PROCUREMENT_STAFF` (EMP-0021) lewat API; ganti `PR-2026-0002` dengan nomor PR dari poin 2:

   ```bash
   TOKEN=$(docker compose exec -T scm-api python -c "import jwt,os,time; print(jwt.encode({'sub':'EMP-0021','role':'PROCUREMENT_STAFF','name':'Staf Pengadaan','exp':int(time.time())+3600}, os.environ['JWT_SECRET'], algorithm='HS256'))")
   curl -s -X POST http://localhost:8003/api/v1/purchase-requests/PR-2026-0002/create-po \
     -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
     -d '{"vendor_code":"VEN-0001","unit_prices":[{"item_sku":"ONT-01","unit_price":350000}]}'
   ```

   Jawaban: `po_no`, `status` `PENDING_APPROVAL`, total Rp350.000 (cukup disetujui SCM_MANAGER).
4. **Pengadaan** › Purchase order: klik **Muat ulang**, buka PO tadi. Klik **Setujui**, lalu **Setujui PO**. Status `APPROVED`.
5. Masih di PO itu: **Terima barang**, gudang `WH-BDG`, ONT-01 `1`, lalu **Catat penerimaan**. Status PO `RECEIVED`.
6. **Permintaan Barang**: `TKT-000911` kembali `READY_TO_ISSUE`. **Aset ONT**: unit baru (nomor seri dari penerimaan) berstatus `RESERVED` untuk permintaan itu.

Bila ada lebih dari satu permintaan `PENDING_STOCK`, barang yang datang dipakai permintaan yang paling lama menunggu lebih dulu.

## Catatan

- **Akun demo.** Seed HRM hanya berisi satu akun SCM (`scm.manager@telconusa.id`). Agar langkah 3 skenario gagal 1 bisa dilakukan lewat layar, SCM perlu meminta HRM menambah akun `PROCUREMENT_STAFF` dan `WAREHOUSE_STAFF` di seed (permintaan lewat PR ke `tracks/hrm.md`).
- **Mengulang dari awal:** `docker compose down -v` lalu jalankan lagi bagian 1. Nomor `SR-…`, `PR-…`, `PO-…`, dan nomor seri di panduan ini berlaku untuk basis data bersih.
- Dashboard (`/`) dan **Audit** (`/audit`, filter entitas `StockRequest`, `PurchaseOrder`, `SerializedUnit`) memperlihatkan jejak semua langkah di atas.

## Hasil uji

- 2026-11-29, mike: langkah 2–5 dijalankan terhadap `scm-api` dan `scm-web` lokal (SQLite, Finance tiruan yang selalu menyetujui, token uji SCM_MANAGER karena HRM tidak dijalankan). Semua hasil yang tertulis di atas tercapai. Bagian 1 (Docker Compose) belum dijalankan penulis.
- Kriteria D-07 meminta panduan dijalankan dari awal oleh orang selain penulisnya; catat hasilnya di sini dan di PR.
