---
track: hrm
owner_team: Kelompok HRM
updated: '2026-12-11'
folders: [apps/hrm-web, services/hrm-api]
owns:
- {entity: Employee, id_format: EMP-0001}
- {entity: Department, id_format: DEP-01}
- {entity: ReferralCode, id_format: REF-EMP0017}
- {entity: ReferralRoster, id_format: pelanggan di bawah staf marketing}
- {entity: TechnicianAvailability, id_format: is_busy dan shift}
- {entity: PayrollRun, id_format: PAY-2026-11}
provides:
  api:
  - {id: POST /api/v1/auth/login, status: LIVE, since: '2026-12-11', test: services/hrm-api/tests/test_contract.py}
  - {id: GET /api/v1/auth/me, status: LIVE, since: '2026-12-11', test: services/hrm-api/tests/test_contract.py}
  - {id: GET /api/v1/employees/available, status: LIVE, since: '2026-12-11', test: services/hrm-api/tests/test_contract.py}
  - {id: 'GET /api/v1/employees/{employee_code}', status: LIVE, since: '2026-12-11', test: services/hrm-api/tests/test_contract.py}
  - {id: 'GET /api/v1/referrals/{code}', status: LIVE, since: '2026-12-11', test: services/hrm-api/tests/test_contract.py}
  - {id: POST /api/v1/referrals, status: LIVE, since: '2026-12-11', test: services/hrm-api/tests/test_contract.py}
  events: []
consumes:
  api: []
  events:
  - {id: referral.used, from: crm, status: MOCKED, since: '2026-12-11', test: services/hrm-api/tests/test_contract.py}
  - {id: technician.rated, from: crm, status: MOCKED, since: '2026-12-11', test: services/hrm-api/tests/test_contract.py}
  - {id: ticket.assigned, from: crm, status: MOCKED, since: '2026-12-11', test: services/hrm-api/tests/test_contract.py}
  - {id: ticket.resolved, from: crm, status: MOCKED, since: '2026-12-11', test: services/hrm-api/tests/test_contract.py}
---

# Track HRM

**Pemilik:** Kelompok HRM. **Folder:** `apps/hrm-web` (dashboard Internal HR dan Internal Karyawan), `services/hrm-api`.

## Lingkup

HRM memiliki karyawan, departemen, ketersediaan teknisi, kode referral staf marketing, dan penggajian. Semua akun staf dibuat oleh HR dan satu akun HRM dipakai untuk masuk ke seluruh modul internal. Penggajian, tunjangan operasional, insentif, dan perhitungan komisi marketing adalah tanggung jawab tim HRM bersama Finance dan **tidak** diatur oleh baseline.

## Slice requirements (acceptance untuk demo)

1. **Akun staf** dibuat HR dan bisa login (`POST /api/v1/auth/login`); token membawa `role`, `city_code`, `department`.
2. **Kode referral**: HR membuat kode untuk setiap staf marketing (`POST /api/v1/referrals`). `GET /api/v1/referrals/{code}` publik dan hanya mengembalikan nama staf dan status aktif.
3. **Daftar teknisi tersedia** (`GET /api/v1/employees/available`, scope `employees:read`) memfilter kota, status aktif, tidak cuti, dan menampilkan `is_busy`, `open_tickets`, `kpi_score`.
4. **Teknisi sibuk dan bebas**: `ticket.assigned` menandai teknisi sibuk; `ticket.resolved` membebaskannya.
5. **Roster referral**: `referral.used` mencatat pelanggan di bawah staf marketing yang bersangkutan, tampil di dashboard Internal HR. Aturan uang dan poin di luar baseline.
6. **Rating teknisi**: `technician.rated` disimpan sebagai salah satu indikator kinerja.
7. **Data karyawan** untuk layanan lain: `GET /api/v1/employees/{employee_code}` (scope `employees:read`).

## Integrasi

- Menyediakan: login, ketersediaan, data karyawan, validasi referral, pembuatan referral.
- Menerima event: `referral.used`, `ticket.assigned`, `ticket.resolved`, `technician.rated`.
- **HRM asli berjalan di luar Docker.** Integrasinya: data karyawan (`GET /api/v1/employees`, `/employees/{id}`, `/departments`) untuk Finance, CRM, SCM; payroll dengan Finance (`POST /api/v1/payroll-requests` dan `GET /api/v1/payroll-requests/{payroll_id}` milik Finance, `GET /api/v1/payroll/{payroll_id}` milik HRM); KPI dari CRM (`GET /api/v1/kpi` milik CRM). API key per kelompok. Rinciannya di `services/hrm-api/README.md`. Kontrak bersama monorepo tetap dilayani `services/hrm-api`.
- Hubungan HRM dengan Finance untuk biaya penggajian dan insentif mengikuti kesepakatan notulen: HRM mengelola penggajian, Finance mencatatnya sebagai pengeluaran. Event `payroll.approved` masih dikirim `shared/events.py` untuk sementara dan belum ada di `contracts/`; tim HRM dan Finance mendefinisikannya sendiri.

## Backlog

Temuan review `services/hrm-api` per 2026-11-25. **P0** dikerjakan lebih dulu.

Status per 2026-12-11: semua P0 dan P1 selesai di `services/hrm-api` (tes di `services/hrm-api/tests`), kecuali event `employee.hired`, `employee.terminated`, dan `leave.approved` yang belum ada di `contracts/` sehingga belum diterbitkan. P2 selesai kecuali cek anggaran pengajuan tenaga kerja (butuh API Finance); sementara pengajuan dibatasi untuk manajer dan Direktur.

| Prioritas | Temuan | Lokasi |
| :--- | :--- | :--- |
| P0 | `receive_event` menerima event tanpa tanda tangan; pakai `create_events_router`. Event `payroll.paid` palsu bisa mengubah status payroll. | `app/main.py` `receive_event` |
| P0 | `approve_payroll_hr` tanpa pemeriksaan status: bisa dipanggil ulang dan menerbitkan ulang `payroll.approved`, juga setelah `PAID`. | `approve_payroll_hr` |
| P1 | `GET /employees/available` tanpa autentikasi; ganti ke token layanan dengan scope `employees:read`. `is_available` boolean manual diganti `is_busy` dari event tiket, ditambah cuti dan shift. | `available_employees`, `toggle_availability` |
| P1 | `GET /referrals/{code}` mengembalikan jumlah pakai dan poin ke publik; kontrak hanya nama dan `is_active`. | `get_referral` |
| P1 | Handler event masih `commission.finalized` dan `referral.used` dengan hitungan insentif sendiri (`REFERRAL_INCENTIVE_RATE`). Tentukan pemilik hitungan bersama Finance; kontrak baru hanya `referral.used`. | `receive_event` |
| P1 | Tidak ada endpoint membuat karyawan atau akun staf oleh HR, persetujuan cuti, `employee.hired`, `employee.terminated`, `leave.approved`. | `app/main.py` |
| P2 | `PAYROLL_STAFF` termasuk `HR_ADMIN_ROLES` sehingga bisa absen atas nama orang lain dan mengubah ketersediaan; pisahkan hak. | `check_in`, `toggle_availability`, `shared/auth.py` |
| P2 | Slip gaji sementara berisi angka karangan (BPJS 4%, PPh 1,5%, transport Rp500.000) saat belum ada `PayrollItem`; tampilkan kosong. | `employee_self_service` |
| P2 | Pengajuan tenaga kerja bisa dibuat semua karyawan tanpa cek anggaran. | `create_requisition` |
| P2 | Kode `REQ-` dibuat dengan `count()+1`; pakai `shared.ids.next_code`. | `create_requisition` |
| P2 | `outbox_events` berstatus `SENT` sejak dibuat dan tidak ada relay; pakai `shared.outbox`. | `models.py`, `approve_payroll_hr` |

## Di luar baseline (milik tim HRM)

Perhitungan payroll (gaji pokok, tunjangan operasional, insentif, BPJS, PPh 21, lembur), persetujuan dua tahap HR dan Finance, slip gaji, aturan insentif marketing berdasarkan penggunaan kode referral, rekrutmen, jadwal, absensi, cuti, lembur, sertifikat, kedisiplinan. Catatan notulen: ketentuan perhitungan insentif marketing masih dibahas.

## Open items

- Endpoint payroll Finance dan KPI CRM untuk HRM asli belum ada di `contracts/`. Tim HRM, Finance, dan CRM menyepakatinya langsung (bentuk JSON di `services/hrm-api/README.md`); kalau ingin dimasukkan ke `contracts/`, perlu PR area bersama yang disetujui keempat track.
- Kontrak event `employee.hired`, `employee.terminated`, dan `leave.approved` (PR area bersama) sebelum HRM menerbitkannya.

- Ketentuan insentif marketing dari penggunaan kode referral (notulen, catatan diskusi berikutnya).
- Rincian komponen gaji (notulen B3) dibuat tim HRM.

## Requests

- dari scm, 2026-11-27: konfirmasi nama role `FINANCE_MANAGER` dan `DIRECTOR` di JWT agar keduanya bisa menyetujui PO di `scm-web`.
- dari scm, 2026-12-02: tambahkan di seed HRM satu akun `PROCUREMENT_STAFF` dan satu akun `WAREHOUSE_STAFF` (departemen `DEP-SCM`). Saat ini hanya ada `scm.manager` (SCM_MANAGER), sedangkan pembuat PO tidak boleh menyetujui PO-nya sendiri, jadi demo pengadaan dan penerimaan barang (`tracks/scm/demo.md`) butuh akun kedua.

## Decisions

- 2026-11-25: akun staf dibuat HR; referral dicatat di HRM sebagai dasar poin kinerja; baseline tidak mengatur payroll atau tunjangan.
- 2026-12-11: menjawab permintaan scm 2026-11-27: nama role di JWT adalah `FINANCE_MANAGER` dan `DIRECTOR` (sama dengan `shared/auth.py`).
- 2026-12-11: menjawab permintaan scm 2026-12-02: seed HRM menambah `EMP-0021` Bagas Wicaksono (`PROCUREMENT_STAFF`, `procurement@telconusa.id`) dan `EMP-0022` Wulan Sari (`WAREHOUSE_STAFF`, `gudang@telconusa.id`), departemen `DEP-SCM`, password seed sama. Seed kini punya satu akun untuk setiap role di `EMPLOYEE_ROLES`.
- 2026-12-11: `is_busy` dan `open_tickets` dihitung dari `ticket.assigned` dan `ticket.resolved`; penugasan ulang memindahkan tiket ke teknisi baru. `is_available` dari HR hanya tanda libur atau izin mendadak. Karyawan dengan cuti disetujui hari ini tidak muncul di daftar tersedia dan berstatus `ON_LEAVE`.
- 2026-12-11: `referral.used` hanya mencatat pelanggan dan poin kinerja; nilai uang insentif tidak dihitung sampai ketentuannya disepakati (Open items).
- 2026-12-11: galat HRM memakai format baku `error` dan tetap menyertakan `detail` berisi pesan yang sama, karena halaman login semua web membaca `data.detail`.
- 2026-12-11: integrasi HRM asli disederhanakan jadi data karyawan untuk ketiga kelompok, payroll (HRM mengirim rincian ke Finance, mengambil invoice, menandai lunas), dan KPI dari CRM. HRM asli tidak lagi meniru kontrak login, referral, dan event tiket; itu tetap di `services/hrm-api`. Override `compose.hrm-remote.yml` dihapus.

## Cara membaca status

| Status | Arti untuk yang disediakan | Arti untuk yang dikonsumsi |
| :--- | :--- | :--- |
| `PLANNED` | Ada di kontrak, belum ada contoh atau implementasi | Belum diintegrasikan |
| `MOCKED` | Contoh respons atau event ada di `contracts/` dan bisa dipakai lewat mock | Sudah diintegrasikan terhadap mock |
| `LIVE` | Sudah diimplementasikan dan lolos tes (`test:` wajib diisi) | Sudah diintegrasikan terhadap layanan asli |
| `CHANGING` | Kontrak sedang diubah; baca bagian Decisions | Sedang menyesuaikan |
| `DEPRECATED` | Akan dihapus; pakai penggantinya | Harus pindah |

Hanya tim pemilik yang mengubah file ini. Tim lain menulis permintaan di bagian **Requests** lewat PR. Setelah mengubah front matter, jalankan `python tools/check_contracts.py` agar `tracks/STATUS.md` ikut diperbarui.
