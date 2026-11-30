export function shortId(id: string | null | undefined): string {
  if (!id) return "-";
  return id.length > 14 ? `${id.slice(0, 12)}..` : id;
}

export function relTime(iso: string | null | undefined): string {
  if (!iso) return "-";
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return iso;
  const diff = Math.round((Date.now() - ts) / 1000);
  if (Math.abs(diff) < 60) return `${diff}s ago`;
  const mins = Math.round(diff / 60);
  if (Math.abs(mins) < 60) return `${mins}m ago`;
  const hrs = Math.round(mins / 60);
  if (Math.abs(hrs) < 24) return `${hrs}h ago`;
  return `${Math.round(hrs / 24)}d ago`;
}

export function fmtUsd(cents: number | null | undefined): string {
  if (cents == null) return "$0.00";
  return `$${(cents / 100).toFixed(2)}`;
}

export function fmtNum(n: number | null | undefined): string {
  if (n == null) return "0";
  return Number(n).toLocaleString();
}
