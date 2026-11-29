import { api, newIdempotencyKey } from "@/lib/api";
import type { TechnicianHoldings, UnitDetail, UnitFilters, UnitSummary } from "./types";

const BASE = "/api/v1/assets/units";

export function listUnits(filters: UnitFilters, signal?: AbortSignal): Promise<UnitSummary[]> {
  const query = new URLSearchParams({ item_sku: "ONT-01", page: String(filters.page), limit: String(filters.limit) });
  if (filters.status) query.set("status", filters.status);
  if (filters.warehouse_code) query.set("warehouse_code", filters.warehouse_code);
  if (filters.technician_employee_id.trim()) query.set("technician_employee_id", filters.technician_employee_id.trim());
  if (filters.serial_number.trim()) query.set("serial_number", filters.serial_number.trim());
  return api<UnitSummary[]>(`${BASE}?${query.toString()}`, { signal });
}

export function getUnit(serial: string, signal?: AbortSignal): Promise<UnitDetail> {
  return api<UnitDetail>(`${BASE}/${encodeURIComponent(serial)}`, { signal });
}

export { newIdempotencyKey };

export function inspectUnit(serial: string, result: "GOOD" | "FAULTY", notes: string, key: string) {
  return api<UnitDetail>(`${BASE}/${encodeURIComponent(serial)}/inspect`, {
    method: "POST",
    body: { result, notes: notes.trim() || null },
    idempotencyKey: key,
  });
}

export function markLost(serial: string, reason: string, key: string) {
  return api<UnitDetail>(`${BASE}/${encodeURIComponent(serial)}/mark-lost`, {
    method: "POST",
    body: { reason: reason.trim() },
    idempotencyKey: key,
  });
}

export function writeOff(serial: string, reason: string, key: string) {
  return api<UnitDetail>(`${BASE}/${encodeURIComponent(serial)}/write-off`, {
    method: "POST",
    body: { reason: reason.trim() },
    idempotencyKey: key,
  });
}

export function getTechnicianHoldings(employeeId: string, signal?: AbortSignal): Promise<TechnicianHoldings> {
  return api<TechnicianHoldings>(`/api/v1/assets/technicians/${encodeURIComponent(employeeId)}`, { signal });
}
