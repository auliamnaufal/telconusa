"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "@/components/Button";
import { Field, inputClass } from "@/components/Field";
import { StatusBadge } from "@/components/StatusBadge";
import { useToast } from "@/components/Toast";
import { getAuth } from "@/lib/auth";
import { ActionModal } from "../stock-requests/ActionModal";
import { getUnit, inspectUnit, markLost, newIdempotencyKey, writeOff } from "./api";
import { INSPECT_ROLES, MARK_LOST_ROLES, WRITE_OFF_ROLES, type UnitDetail } from "./types";

type ReasonAction = "mark-lost" | "write-off";

const REASON_ACTIONS: Record<ReasonAction, { title: string; submit: string; done: string; call: typeof markLost }> = {
  "mark-lost": { title: "Tandai hilang", submit: "Tandai hilang", done: "Unit ditandai hilang", call: markLost },
  "write-off": { title: "Hapus buku", submit: "Hapus buku", done: "Unit dihapus buku", call: writeOff },
};

function formatDate(value: string | null): string {
  return value ? new Date(value).toLocaleString("id-ID", { dateStyle: "medium", timeStyle: "short" }) : "-";
}

function Info({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs uppercase tracking-wide text-slate-500">{label}</dt>
      <dd className="mt-0.5 text-sm font-semibold text-slate-900">{children}</dd>
    </div>
  );
}

function InspectDialog({ unit, onClose, onDone }: { unit: UnitDetail; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  // Kunci idempotensi dibuat sekali per dialog dan dipakai ulang bila pengguna mencoba lagi setelah galat.
  const key = useRef(newIdempotencyKey());
  const [result, setResult] = useState<"GOOD" | "FAULTY">("GOOD");
  const [notes, setNotes] = useState("");
  const [loading, setLoading] = useState(false);

  async function submit() {
    setLoading(true);
    try {
      await inspectUnit(unit.serial_number, result, notes, key.current);
      toast.success(result === "GOOD" ? "Unit kembali ke stok layak pakai" : "Unit ditandai rusak");
      onDone();
    } catch (error) {
      toast.error(error);
    } finally {
      setLoading(false);
    }
  }

  return (
    <ActionModal title={`Periksa ${unit.serial_number}`} submitLabel="Simpan hasil" loading={loading} onSubmit={submit} onClose={onClose}>
      <Field label="Hasil pemeriksaan">
        <select className={inputClass} value={result} onChange={(e) => setResult(e.target.value as "GOOD" | "FAULTY")}>
          <option value="GOOD">Baik (masuk stok tersedia)</option>
          <option value="FAULTY">Rusak (masuk stok rusak)</option>
        </select>
      </Field>
      <Field label="Catatan" hint="Opsional">
        <textarea className={inputClass} rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} />
      </Field>
    </ActionModal>
  );
}

function ReasonDialog({ unit, action, onClose, onDone }: { unit: UnitDetail; action: ReasonAction; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const key = useRef(newIdempotencyKey());
  const [reason, setReason] = useState("");
  const [loading, setLoading] = useState(false);
  const config = REASON_ACTIONS[action];

  async function submit() {
    setLoading(true);
    try {
      await config.call(unit.serial_number, reason, key.current);
      toast.success(config.done);
      onDone();
    } catch (error) {
      toast.error(error);
    } finally {
      setLoading(false);
    }
  }

  return (
    <ActionModal
      title={`${config.title} ${unit.serial_number}`}
      submitLabel={config.submit}
      danger
      loading={loading}
      disabled={!reason.trim()}
      onSubmit={submit}
      onClose={onClose}
    >
      <Field label="Alasan" hint="Wajib diisi">
        <textarea className={inputClass} rows={3} value={reason} onChange={(e) => setReason(e.target.value)} />
      </Field>
    </ActionModal>
  );
}

export function AssetDetail({ serialNumber }: { serialNumber: string }) {
  const toast = useToast();
  const [unit, setUnit] = useState<UnitDetail | null>(null);
  const [inspecting, setInspecting] = useState(false);
  const [reasonAction, setReasonAction] = useState<ReasonAction | null>(null);
  const role = getAuth().user?.role ?? "";
  const canInspect = INSPECT_ROLES.includes(role);
  const canMarkLost = MARK_LOST_ROLES.includes(role);
  const canWriteOff = WRITE_OFF_ROLES.includes(role);

  const load = useCallback(() => {
    getUnit(serialNumber).then(setUnit).catch(toast.error);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [serialNumber]);

  useEffect(load, [load]);

  if (!unit) return <p className="text-sm text-slate-500">Memuat...</p>;

  return (
    <div>
      <Link href="/assets" className="text-sm text-slate-500 hover:text-slate-800">
        &larr; Aset ONT
      </Link>
      <div className="mt-2 flex flex-wrap items-center gap-3">
        <h1 className="font-mono-num text-2xl font-extrabold text-slate-900">{unit.serial_number}</h1>
        <StatusBadge status={unit.status} />
        {canInspect && unit.status === "RETURNED" && <Button onClick={() => setInspecting(true)}>Periksa</Button>}
        {canMarkLost && (unit.status === "WITH_TECHNICIAN" || unit.status === "INSTALLED") && (
          <Button variant="secondary" onClick={() => setReasonAction("mark-lost")}>
            Tandai hilang
          </Button>
        )}
        {canWriteOff && (unit.status === "FAULTY" || unit.status === "LOST") && (
          <Button variant="danger" onClick={() => setReasonAction("write-off")}>
            Hapus buku
          </Button>
        )}
      </div>

      <dl className="mt-6 grid grid-cols-2 gap-4 rounded-xl border border-slate-200 bg-white p-4 md:grid-cols-4">
        <Info label="Barang">{unit.item_sku}</Info>
        <Info label="Gudang">{unit.warehouse_code}</Info>
        <Info label="Teknisi">{unit.technician_employee_id ?? "-"}</Info>
        <Info label="Permintaan barang">{unit.stock_request_no ?? "-"}</Info>
        <Info label="Tiket terpasang">{unit.installed_ticket_code ?? "-"}</Info>
        <Info label="Penerimaan (GR)">{unit.received_gr_no ?? "-"}</Info>
        <Info label="Diterima">{formatDate(unit.received_at)}</Info>
      </dl>

      <h2 className="mt-8 font-display text-lg font-bold text-slate-900">Riwayat status</h2>
      <ol className="mt-3 space-y-2">
        {unit.history.map((row, index) => (
          <li key={`${row.at}-${index}`} className="flex flex-wrap items-center gap-3 rounded-lg border border-slate-200 bg-white px-4 py-2.5 text-sm">
            <span className="w-40 text-slate-500">{formatDate(row.at)}</span>
            {row.from_status ? <StatusBadge status={row.from_status} /> : <span className="text-slate-400">baru</span>}
            <span aria-hidden>&rarr;</span>
            <StatusBadge status={row.to_status} />
            <span className="font-mono-num text-xs text-slate-500">{row.ref ?? ""}</span>
            <span className="ml-auto text-xs text-slate-500">{row.by ?? ""}</span>
          </li>
        ))}
      </ol>

      {inspecting && (
        <InspectDialog
          unit={unit}
          onClose={() => setInspecting(false)}
          onDone={() => {
            setInspecting(false);
            load();
          }}
        />
      )}
      {reasonAction && (
        <ReasonDialog
          unit={unit}
          action={reasonAction}
          onClose={() => setReasonAction(null)}
          onDone={() => {
            setReasonAction(null);
            load();
          }}
        />
      )}
    </div>
  );
}
