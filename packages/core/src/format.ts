/** Indian-style number + date formatting shared by web, PWA and (later) the native app. */

const IST = "Asia/Kolkata";

/** 1234567 → "12,34,567" (Indian digit grouping). */
export function formatIndianNumber(n: number, fractionDigits = 0): string {
  return new Intl.NumberFormat("en-IN", {
    maximumFractionDigits: fractionDigits,
    minimumFractionDigits: 0,
  }).format(n);
}

/** 12_500_000 → "1.25 crore", 450_000 → "4.5 lakh". */
export function formatLakhCrore(n: number, lang: "en" | "hi" = "en"): string {
  const abs = Math.abs(n);
  const words = lang === "hi" ? { crore: "करोड़", lakh: "लाख" } : { crore: "crore", lakh: "lakh" };
  if (abs >= 1e7) return `${trim(n / 1e7)} ${words.crore}`;
  if (abs >= 1e5) return `${trim(n / 1e5)} ${words.lakh}`;
  return formatIndianNumber(n);
}

/** ₹ amounts, compacted to lakh/crore above 1 lakh. */
export function formatINR(n: number, lang: "en" | "hi" = "en"): string {
  return `₹${Math.abs(n) >= 1e5 ? formatLakhCrore(n, lang) : formatIndianNumber(n)}`;
}

export function formatIST(iso: string | Date, opts: Intl.DateTimeFormatOptions = { dateStyle: "medium" }): string {
  const d = typeof iso === "string" ? new Date(iso) : iso;
  return new Intl.DateTimeFormat("en-IN", { timeZone: IST, ...opts }).format(d);
}

/** "3 hours ago" style relative time, in English or Hindi. */
export function formatRelative(iso: string | Date, now: Date = new Date(), lang: "en" | "hi" = "en"): string {
  const d = typeof iso === "string" ? new Date(iso) : iso;
  const seconds = Math.round((d.getTime() - now.getTime()) / 1000);
  const rtf = new Intl.RelativeTimeFormat(lang === "hi" ? "hi-IN" : "en-IN", { numeric: "auto" });
  const units: [Intl.RelativeTimeFormatUnit, number][] = [
    ["year", 31_536_000],
    ["month", 2_592_000],
    ["week", 604_800],
    ["day", 86_400],
    ["hour", 3_600],
    ["minute", 60],
  ];
  for (const [unit, secs] of units) {
    if (Math.abs(seconds) >= secs) return rtf.format(Math.round(seconds / secs), unit);
  }
  return rtf.format(seconds, "second");
}

export function formatMetric(value: number, unit: string | null | undefined): string {
  if (unit === "%") return `${formatIndianNumber(value, 1)}%`;
  if (unit === "₹" || unit === "INR") return formatINR(value);
  return unit ? `${formatIndianNumber(value, 1)} ${unit}` : formatIndianNumber(value, 1);
}

function trim(x: number): string {
  return (Math.round(x * 100) / 100).toString();
}
