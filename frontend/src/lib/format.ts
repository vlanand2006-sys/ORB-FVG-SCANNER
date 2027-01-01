export function formatINR(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  return `₹${value.toLocaleString("en-IN", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })}`;
}

export function formatPct(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  const sign = value > 0 ? "+" : "";
  return `${sign}${value.toFixed(2)}%`;
}

export function formatRvol(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  return `${value.toFixed(2)}×`;
}

export function formatCompactVol(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  if (value >= 1e7) return `${(value / 1e7).toFixed(2)}Cr`;
  if (value >= 1e5) return `${(value / 1e5).toFixed(2)}L`;
  if (value >= 1e3) return `${(value / 1e3).toFixed(1)}K`;
  return Math.round(value).toString();
}

export function formatDelaySeconds(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return "—";
  const s = Math.max(0, Math.round(seconds));
  const formatted = `${s.toLocaleString("en-IN")}s`;
  if (s < 120) return formatted;
  if (s < 3600) {
    const mins = Math.floor(s / 60);
    return `${formatted} (${mins}m)`;
  }
  const hrs = Math.floor(s / 3600);
  const mins = Math.floor((s % 3600) / 60);
  return `${formatted} (${hrs}h ${mins}m)`;
}

export function formatISTTime(iso: string | null | undefined, withDate = false): string {
  if (!iso) return "—";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return "—";
  const opts: Intl.DateTimeFormatOptions = {
    timeZone: "Asia/Kolkata",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  };
  if (withDate) {
    opts.day = "2-digit";
    opts.month = "short";
  }
  return `${new Intl.DateTimeFormat("en-IN", opts).format(dt)} IST`;
}

export function formatMarketStatus(status: string): string {
  switch (status) {
    case "LIVE_TRADING":
      return "Live Session";
    case "OPENING_RANGE":
      return "Opening Range";
    case "PRE_OPEN":
      return "Pre-Open";
    case "NO_NEW_ENTRIES":
      return "Closing Window";
    case "WEEKEND_CLOSED":
      return "Weekend Closed";
    case "CLOSED":
      return "Market Closed";
    default:
      return status.replace(/_/g, " ");
  }
}

export function formatReason(reason: string | null | undefined): string {
  if (!reason) return "—";
  const map: Record<string, string> = {
    RETEST_CONFIRMED: "Retest confirmed",
    AWAITING_RETEST: "Awaiting FVG retest",
    FVG_INVALIDATED: "Closed through FVG",
    RETEST_WINDOW_EXPIRED: "Exceeded 6-candle window",
    LOW_VOLUME: "Breakout vol < 1.5× avg",
    MISSING_OR_INVALID_VOLUME: "Missing/invalid volume",
    VWAP_FILTER: "Failed VWAP filter",
    NO_CANDLE_DATA: "No candle data",
  };
  return map[reason] || reason.replace(/_/g, " ").toLowerCase();
}
