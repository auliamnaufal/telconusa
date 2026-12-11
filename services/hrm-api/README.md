# HRM API

Ada dua HRM:

| | Untuk | Basis data |
| :--- | :--- | :--- |
| **`services/hrm-api`** (folder ini) | Kontrak bersama monorepo (`contracts/openapi/hrm.yaml`): login semua web, ketersediaan teknisi, data karyawan, referral, event tiket. Dipakai crm-web, scm-web, finance-web di Docker | MySQL di Docker |
| **HRM asli** | Aplikasi HRM kelompok HRM (dashboard HR, absensi, cuti, payroll, rekrutmen) yang berjalan di laptop tim HRM dan dibuka lewat ngrok. Integrasinya sengaja dibuat kecil: **payroll dengan Finance** dan **KPI dari CRM** | PostgreSQL (Supabase) |

Layanan monorepo tetap memakai `services/hrm-api` untuk login dan data karyawan. HRM asli tidak lagi meniru
kontrak itu, jadi `HRM_API_URL_INTERNAL` dan `NEXT_PUBLIC_HRM_API_URL` jangan diarahkan ke ngrok HRM asli.

## Integrasi dengan HRM asli

Semua panggilan memakai `Authorization: Bearer <API key>` dan header `ngrok-skip-browser-warning: 1`.
Alamat ngrok HRM asli dan API key HRM diberikan tim HRM (dibuat di halaman **Koneksi modul** HRM). Alamat ngrok
dan API key kalian dikirim ke tim HRM, lalu diisi di halaman yang sama; tidak perlu restart.

Kedua kelompok cukup menyediakan `GET /api/v1/health` (jawab 200) supaya HRM bisa menampilkan status Tersambung.

### Finance: payroll

HRM yang memulai. Setelah payroll disetujui Manajer HR, Staf Payroll HRM mengirim rincian pembayaran ke Finance,
lalu mengambil invoice dari Finance, lalu menandai lunas di HRM (slip gaji terbit).

1. **HRM memanggil `POST /api/v1/payroll-requests` milik Finance**

   ```json
   {
     "payroll_id": "PAY-2026-11",
     "period_start": "2026-10-21", "period_end": "2026-11-20", "pay_date": "2026-11-28",
     "status": "HR_APPROVED",
     "employee_count": 1, "total_net_pay": 6432209, "total_employer_cost": 614400,
     "employees": [
       {"employee_id": "EMP-0042", "name": "Rina Marlina", "position": "Teknisi Lapangan",
        "department": "Operasional", "cost_center": "CC-600",
        "bank_name": "BANK CONTOH", "account_number": "0000000042", "account_name": "Rina Marlina",
        "gross_pay": 6760115, "deductions": 327906, "net_pay": 6432209, "employer_cost": 614400}
     ]
   }
   ```

   Jawab 200/201. Kalau Finance langsung menerbitkan invoice, sertakan isi invoice di jawaban (bentuk sama dengan langkah 2).
   Kirim ulang dengan `payroll_id` yang sama berarti rincian diperbarui, bukan permintaan baru.

2. **HRM memanggil `GET /api/v1/payroll-requests/{payroll_id}` milik Finance**

   ```json
   {"invoice_no": "INV-PAY-2026-11", "invoice_date": "2026-11-27", "amount": 6432209, "status": "ISSUED"}
   ```

   Sebelum invoice terbit, jawab 200 tanpa `invoice_no` (misalnya `{"status": "PENDING"}`). `amount` sebaiknya sama
   dengan `total_net_pay`; kalau berbeda HRM menampilkan peringatan.

3. Finance juga bisa menarik rincian yang sama kapan saja dari **`GET /api/v1/payroll/{payroll_id}` milik HRM**
   (409 kalau payroll belum disetujui Manajer HR).

Kalau API Finance belum siap, HRM bisa mengunduh rincian sebagai file JSON dan mencatat nomor invoice secara manual.

### CRM: KPI

**HRM memanggil `GET /api/v1/kpi?employee_id=EMP-0042&period=2026-Q4` milik CRM** saat Staf HR mengisi penilaian
kinerja dengan sumber KPI dari CRM.

```json
{"score": 87.5, "kpi_id": "KPI-2026Q4-0042"}
```

`score` 0 sampai 100. Jawab 404 kalau karyawan atau periodenya tidak punya KPI.

### Catatan ngrok

- Akun ngrok gratis menampilkan halaman peringatan untuk lalu lintas browser; panggilan HRM sudah menyertakan
  `ngrok-skip-browser-warning: 1`.
- Cek cepat: `curl https://<alamat-ngrok-hrm>/api/v1/health` harus menjawab `{"status": "ok", ...}`.
- Kode karyawan di HRM asli (misalnya `EMP-0042` Rina) berbeda dengan seed folder ini.

## Akun seed folder ini

Password semua akun seed: `telconusa123`. Satu akun untuk setiap role.

| Kode | Email | Role |
| :--- | :--- | :--- |
| EMP-0001 | direktur@telconusa.id | DIRECTOR |
| EMP-0010 | crm.manager@telconusa.id | CRM_MANAGER |
| EMP-0011 | cs.agent@telconusa.id | CS_AGENT |
| EMP-0012 | sales.manager@telconusa.id | SALES_MANAGER |
| EMP-0017 | budi@telconusa.id | MARKETING (kode referral REF-EMP0017) |
| EMP-0018 | sales@telconusa.id | SALES_EXEC |
| EMP-0020 | scm.manager@telconusa.id | SCM_MANAGER |
| EMP-0021 | procurement@telconusa.id | PROCUREMENT_STAFF |
| EMP-0022 | gudang@telconusa.id | WAREHOUSE_STAFF |
| EMP-0030 | finance.manager@telconusa.id | FINANCE_MANAGER |
| EMP-0031 | accountant@telconusa.id | ACCOUNTANT |
| EMP-0032 | ar@telconusa.id | AR_STAFF |
| EMP-0033 | ap@telconusa.id | AP_STAFF |
| EMP-0040 | hr.manager@telconusa.id | HR_MANAGER |
| EMP-0041 | hr.staff@telconusa.id | HR_STAFF |
| EMP-0045 | payroll@telconusa.id | PAYROLL_STAFF |
| EMP-0042, 0043, 0044 | rina@, doni@, fajar@telconusa.id | TECHNICIAN (BDG, BDG, SBY) |

## Menjalankan dan menguji folder ini

```bash
docker compose up -d --build mysql hrm-api
pytest -q services/hrm-api/tests      # dari root repo, PYTHONPATH=services:services/hrm-api
```

`is_busy` dan `open_tickets` dihitung dari event tiket CRM. Karyawan dengan cuti disetujui hari ini tidak muncul di
daftar tersedia dan berstatus `ON_LEAVE`. `POST /api/v1/payroll-runs/{period}/approve-hr` hanya sekali per periode dan
menerbitkan `payroll.approved` lewat outbox.
