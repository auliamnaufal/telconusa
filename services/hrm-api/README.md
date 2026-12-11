# HRM API

Ada dua HRM yang menjawab kontrak yang sama (`contracts/openapi/hrm.yaml`):

| | Untuk | Basis data |
| :--- | :--- | :--- |
| **HRM asli** | Demo dan integrasi antarkelompok. Aplikasi HRM kelompok HRM (dashboard HR, absensi, cuti, payroll, rekrutmen) yang berjalan di laptop tim HRM dan dibuka lewat ngrok | PostgreSQL (Supabase) |
| **`services/hrm-api`** (folder ini) | Pengembangan lokal saat HRM asli tidak menyala. Endpoint, event, dan format galatnya sama; datanya seed demo monorepo | MySQL di Docker |

Alamat ngrok HRM asli dibagikan tim HRM saat aplikasinya dinyalakan (tercetak di jendela `start.bat` mereka).

## Menyambung ke HRM asli

1. **Secret sama.** `JWT_SECRET` dan `HMAC_WEBHOOK_SECRET` di `.env` kalian harus sama persis dengan milik tim HRM
   (di sisi HRM tersimpan sebagai `TELCONUSA_JWT_SECRET` dan `TELCONUSA_HMAC_SECRET`). Minta lewat chat pribadi,
   jangan di-commit. Dengan secret yang sama, token login dari HRM berlaku di semua layanan, dan token layanan
   kalian diterima HRM.
2. **Layanan API** (crm-api, scm-api, finance-api). Tambahkan di `.env`, lalu nyalakan ulang layanannya:

   ```bash
   HRM_API_URL_INTERNAL=https://<alamat-ngrok-hrm>
   ```

   Panggilan `GET /api/v1/employees/available`, `GET /api/v1/employees/{code}`, `GET /api/v1/referrals/{code}` dan
   event `referral.used`, `ticket.assigned`, `ticket.resolved`, `technician.rated` langsung menuju HRM asli.
3. **Web** (login semua web lewat HRM). `NEXT_PUBLIC_HRM_API_URL` di `docker-compose.yml` masih terkunci ke
   `http://localhost:8002`, jadi pakai file override di folder ini:

   ```bash
   # .env
   HRM_REMOTE_URL=https://<alamat-ngrok-hrm>
   docker compose -f docker-compose.yml -f services/hrm-api/compose.hrm-remote.yml up -d crm-api crm-web
   ```

   HRM asli mengizinkan CORS dari semua origin tanpa cookie, jadi login dari browser langsung jalan.
4. **Event dari HRM ke kalian.** HRM asli mengirim event ke `<alamat kalian>/internal/events` dengan header
   `X-TelcoNusa-Signature`. Kalau ingin menerimanya, buka layanan kalian lewat ngrok juga dan kirim alamatnya ke tim HRM.

### Catatan ngrok

- Akun ngrok gratis menampilkan halaman peringatan untuk lalu lintas browser. Panggilan dari web kalian ke HRM
  sebaiknya menyertakan header `ngrok-skip-browser-warning: 1` (sudah diizinkan CORS HRM). Panggilan antarlayanan
  dengan httpx tidak terkena halaman ini.
- Cek cepat: `curl https://<alamat-ngrok-hrm>/health` harus menjawab `{"status": "ok", ...}`.

## Akun di HRM asli

Data karyawan HRM asli berbeda dari seed monorepo: kode, nama, dan email tidak sama. Saat tersambung ke HRM asli,
login dan kode karyawan memakai daftar ini. Password diberikan tim HRM lewat chat pribadi.

| Kode | Email | Role | Kota |
| :--- | :--- | :--- | :--- |
| EMP-0001 | hendra@telkonusa.test | DIRECTOR | JKT |
| EMP-0002 | sari@telkonusa.test | HR_MANAGER | JKT |
| EMP-0003 | dimas@telkonusa.test | PAYROLL_STAFF | JKT |
| EMP-0004 | maya@telkonusa.test | FINANCE_MANAGER | JKT |
| EMP-0005 | fajar@telkonusa.test | AP_STAFF | JKT |
| EMP-0006 | agus@telkonusa.test | SCM_MANAGER | BDG |
| EMP-0007 | teguh@telkonusa.test | CRM_MANAGER (supervisor teknisi) | JKT |
| EMP-0008 | dewi@telkonusa.test | PROCUREMENT_STAFF | BDG |
| EMP-0010 | lina@telkonusa.test | HR_STAFF | JKT |
| EMP-0042 | rina@telkonusa.test | TECHNICIAN | JKT |
| EMP-0046 | nadia@telkonusa.test | CS_AGENT | JKT |
| EMP-0048 | wulan@telkonusa.test | WAREHOUSE_STAFF | BDG |

Kode referral aktif di HRM asli: `REF-EMP0047` (Rizky Ananda, SALES_EXEC). Teknisi lain tanpa akun login
(EMP-0043, EMP-0044, dst.) tetap muncul di `GET /api/v1/employees/available`.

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
