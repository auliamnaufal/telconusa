"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Button } from "@/components/Button";
import { DataTable, type Column } from "@/components/DataTable";
import { inputClass } from "@/components/Field";
import { StatusBadge } from "@/components/StatusBadge";
import { useToast } from "@/components/Toast";
import { getTechnicianHoldings, listUnits } from "./api";
import { UNIT_STATUSES, WAREHOUSES, type TechnicianHoldings, type UnitFilters, type UnitSummary } from "./types";

const LIMIT = 20;
const EMPLOYEE_ID = /^EMP-\d{4,}$/;

function HoldingsPanel({ employeeId }: { employeeId: string }) {
  const toast = useToast();
  const [holdings, setHoldings] = useState<TechnicianHoldings | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    setHoldings(null);
    getTechnicianHoldings(employeeId, controller.signal)
      .then(setHoldings)
      .catch((error) => {
        if (error?.name !== "AbortError") toast.error(error);
      });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [employeeId]);

  if (!holdings) return null;
  const full = holdings.count >= holdings.limit;
  return (
    <div className={`mt-4 rounded-xl border px-4 py-3 text-sm ${full ? "border-rose-200 bg-rose-50 text-rose-900" : "border-slate-200 bg-white text-slate-700"}`}>
      <span className="font-semibold">{holdings.employee_id}</span> memegang{" "}
      <span className="font-mono-num font-semibold">
        {holdings.count} dari {holdings.limit}
      </span>{" "}
      unit ONT (status WITH_TECHNICIAN).{full && " Batas tercapai: pengeluaran ONT berikutnya untuk teknisi ini akan ditolak."}
    </div>
  );
}

export function AssetList() {
  const router = useRouter();
  const toast = useToast();
  const [filters, setFilters] = useState<UnitFilters>({
    status: "",
    warehouse_code: "",
    technician_employee_id: "",
    serial_number: "",
    page: 1,
    limit: LIMIT,
  });
  const [rows, setRows] = useState<UnitSummary[] | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    setRows(null);
    listUnits(filters, controller.signal)
      .then(setRows)
      .catch((error) => {
        if (error?.name !== "AbortError") {
          toast.error(error);
          setRows([]);
        }
      });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filters]);

  function update(patch: Partial<UnitFilters>) {
    setFilters((current) => ({ ...current, ...patch, page: patch.page ?? 1 }));
  }

  const columns: Column<UnitSummary>[] = [
    { key: "serial_number", header: "Nomor seri", className: "font-mono-num font-semibold" },
    { key: "status", header: "Status", render: (row) => <StatusBadge status={row.status} /> },
    { key: "warehouse_code", header: "Gudang" },
    { key: "technician_employee_id", header: "Teknisi", render: (row) => row.technician_employee_id ?? "-" },
    { key: "stock_request_no", header: "Permintaan", className: "font-mono-num", render: (row) => row.stock_request_no ?? "-" },
    { key: "installed_ticket_code", header: "Tiket terpasang", className: "font-mono-num", render: (row) => row.installed_ticket_code ?? "-" },
  ];

  return (
    <div>
      <h1 className="font-display text-2xl font-extrabold text-slate-900">Aset ONT</h1>
      <p className="mt-1 text-sm text-slate-500">Register ONT per nomor seri. Pilih baris untuk melihat riwayat status dan memeriksa unit retur.</p>

      <div className="mt-6 flex flex-wrap items-end gap-3">
        <label className="text-sm">
          <span className="mb-1 block font-semibold text-slate-700">Status</span>
          <select className={inputClass} value={filters.status} onChange={(e) => update({ status: e.target.value })}>
            <option value="">Semua</option>
            {UNIT_STATUSES.map((status) => (
              <option key={status} value={status}>
                {status}
              </option>
            ))}
          </select>
        </label>
        <label className="text-sm">
          <span className="mb-1 block font-semibold text-slate-700">Gudang</span>
          <select className={inputClass} value={filters.warehouse_code} onChange={(e) => update({ warehouse_code: e.target.value })}>
            <option value="">Semua</option>
            {WAREHOUSES.map((code) => (
              <option key={code} value={code}>
                {code}
              </option>
            ))}
          </select>
        </label>
        <label className="text-sm">
          <span className="mb-1 block font-semibold text-slate-700">Teknisi</span>
          <input
            className={inputClass}
            placeholder="EMP-0042"
            value={filters.technician_employee_id}
            onChange={(e) => update({ technician_employee_id: e.target.value })}
          />
        </label>
        <label className="text-sm">
          <span className="mb-1 block font-semibold text-slate-700">Nomor seri</span>
          <input
            className={inputClass}
            placeholder="SN-ONT-2026-"
            value={filters.serial_number}
            onChange={(e) => update({ serial_number: e.target.value })}
          />
        </label>
      </div>

      {EMPLOYEE_ID.test(filters.technician_employee_id.trim()) && <HoldingsPanel employeeId={filters.technician_employee_id.trim()} />}

      <div className="mt-4">
        <DataTable
          columns={columns}
          rows={rows as (UnitSummary & Record<string, unknown>)[] | null}
          rowKey={(row) => row.serial_number}
          empty="Tidak ada unit untuk filter ini."
          onRowClick={(row) => router.push(`/assets/${encodeURIComponent(row.serial_number)}`)}
        />
      </div>

      <div className="mt-4 flex items-center justify-end gap-2 text-sm text-slate-600">
        <Button variant="secondary" disabled={filters.page <= 1} onClick={() => update({ page: filters.page - 1 })}>
          Sebelumnya
        </Button>
        <span>Halaman {filters.page}</span>
        <Button variant="secondary" disabled={!rows || rows.length < LIMIT} onClick={() => update({ page: filters.page + 1 })}>
          Berikutnya
        </Button>
      </div>
    </div>
  );
}
