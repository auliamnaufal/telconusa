export type UnitStatus = "IN_STOCK" | "RESERVED" | "WITH_TECHNICIAN" | "INSTALLED" | "RETURNED" | "FAULTY" | "LOST" | "WRITTEN_OFF";

export interface UnitSummary {
  serial_number: string;
  item_sku: string;
  warehouse_code: string;
  status: UnitStatus;
  stock_request_no: string | null;
  technician_employee_id: string | null;
  installed_ticket_code: string | null;
  received_gr_no: string | null;
  received_at: string | null;
}

export interface UnitHistoryRow {
  from_status: UnitStatus | null;
  to_status: UnitStatus;
  ref: string | null;
  by: string | null;
  at: string | null;
}

export interface UnitDetail extends UnitSummary {
  history: UnitHistoryRow[];
}

export interface UnitFilters {
  status: string;
  warehouse_code: string;
  technician_employee_id: string;
  serial_number: string;
  page: number;
  limit: number;
}

// Peran yang boleh memeriksa unit retur (spec bagian 1.2).
export const INSPECT_ROLES = ["SCM_MANAGER", "WAREHOUSE_STAFF"];
export const UNIT_STATUSES: UnitStatus[] = ["IN_STOCK", "RESERVED", "WITH_TECHNICIAN", "INSTALLED", "RETURNED", "FAULTY", "LOST", "WRITTEN_OFF"];
export const WAREHOUSES = ["WH-BKS", "WH-BDG", "WH-SBY"];

export interface TechnicianHoldings {
  employee_id: string;
  count: number;
  limit: number;
  units: UnitSummary[];
}

// Tandai hilang: peran gudang; hapus buku: hanya Manajer SCM (spec bagian 5.2).
export const MARK_LOST_ROLES = ["SCM_MANAGER", "WAREHOUSE_STAFF"];
export const WRITE_OFF_ROLES = ["SCM_MANAGER"];
