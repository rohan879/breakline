export const EMPTY = "—";

export function fmt(value: number | null | undefined, digits = 3): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return EMPTY;
  }
  return value.toFixed(digits);
}

export function fmtInt(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return EMPTY;
  }
  return String(Math.round(value));
}

export function fmtPct(
  value: number | null | undefined,
  digits = 1,
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return EMPTY;
  }
  return `${(value * 100).toFixed(digits)}%`;
}

export function fmtUsd(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return EMPTY;
  }
  return `$${value.toFixed(4)}`;
}

export function fmtGbp(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return EMPTY;
  }
  return `£${Math.round(value).toLocaleString("en-GB")}`;
}

export function fmtBool(value: boolean | null | undefined): string {
  if (value === null || value === undefined) {
    return "pending";
  }
  return value ? "yes" : "no";
}

export function fmtSeconds(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "not reached";
  }
  return `${value.toFixed(1)} s`;
}

export function fmtMin(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "not reached";
  }
  return `${value.toFixed(2)} min`;
}
