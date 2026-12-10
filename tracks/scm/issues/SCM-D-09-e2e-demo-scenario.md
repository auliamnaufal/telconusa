---
id: SCM-D-09
title: "Tes skenario demo end-to-end dan skenario gagal"
slice: D
tier: 1
priority: P0
owner: mike
status: DONE
contract: "none"
depends_on: [SCM-0, SCM-A-06, SCM-B-04, SCM-C-03]
touches:
  - "services/scm-api/tests/e2e/**"
spec: "spec.md#11-pengujian"
---

# SCM-D-09: Tes skenario demo end-to-end dan skenario gagal

## Konteks

Satu tes yang membuktikan slice-slice menyatu.

## Yang dikerjakan

- Tes memakai implementasi nyata semua port (tanpa fake) dan event bertanda tangan: `ticket.created` → `READY_TO_ISSUE` → `ticket.assigned` → `issue` → `ticket.items_reported` → `RETURNED` → pemeriksaan unit.
- Skenario gagal 1: stok ONT 0 → `PENDING_STOCK` → PR (Finance palsu `approved`) → PO → persetujuan → penerimaan barang → permintaan kembali `READY_TO_ISSUE`.
- Skenario gagal 2: `ticket.created` ganda tetap satu permintaan. Skenario 3: Finance mati → PR tetap `PENDING_BUDGET`; event tetap di outbox. Skenario 5: event tanpa tanda tangan `401`.

## Kriteria penerimaan

- [x] Semua skenario di atas lulus dengan `pytest -q services/scm-api/tests/e2e`.
- [x] Nomor seri ONT di `stock.issued` sama dengan unit yang `INSTALLED`.
- [x] Setelah seluruh alur, invarian saldo = unit (spec seed) tetap benar.

## Catatan progres

- Semua port memakai implementasi nyata: Slice A, Slice B (`scm/SCM-B-procurement`), dan Slice C (`review/scm-c-patches`) di-merge ke branch ini. `InterimAssets` sudah dihapus.
- Langkah pemeriksaan unit (`test_unused_ont_is_inspected_back_into_stock`) tidak lagi di-skip dan lulus lewat `POST /assets/units/{serial_number}/inspect`.
- Branch ini membawa commit Slice B dan C; status `DONE` berlaku saat keduanya masuk `feat/scm-spec`.

## Tes

- `tests/e2e/test_demo_flow.py` dan `test_failure_scenarios.py`.

## Selesai bila

- [x] Semua kriteria di atas terpenuhi dan tes issue ini lulus (`pytest -q services/scm-api/tests`).
- [x] Hanya berkas di `touches` yang berubah, selain baris `status` issue ini dan baris kontrak terkait di `tracks/scm.md`.
- [x] `status` issue ini diubah menjadi `DONE` di PR yang sama.
