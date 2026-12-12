import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

/**
 * Render an amount in a specific ISO currency, the way that currency is
 * actually written - symbol placement, grouping and decimals are the
 * locale's, not ours. Prices here are whole units, so no cents are shown.
 */
const CURRENCY_LOCALE: Record<string, string> = { JPY: "ja-JP", VND: "vi-VN", USD: "en-US" };
export function formatMoney(amount: number, currency: string): string {
  return new Intl.NumberFormat(CURRENCY_LOCALE[currency] ?? "en-US", {
    style: "currency",
    currency,
    maximumFractionDigits: 0,
  }).format(amount);
}

/**
 * Payment figures arrive from the API in minor units, because a cent is the
 * only way to store dollars without losing the change. Yen and dong have no
 * decimal subunit at all, so their minor unit is the unit itself - dividing
 * them by 100 would shrink a Japanese payment to a hundredth of itself.
 */
const MINOR_UNITS: Record<string, number> = { JPY: 1, VND: 1, USD: 100 };

export function formatMinor(amountMinor: number, currency: string): string {
  return formatMoney(amountMinor / (MINOR_UNITS[currency] ?? 1), currency);
}

/**
 * The same figure with its small change kept. A tutor's 20-minute lesson is
 * worth $3.33; the price formatter above would show $3 and understate it.
 */
export function formatMinorExact(amountMinor: number, currency: string): string {
  const units = MINOR_UNITS[currency] ?? 1;
  const decimals = units === 100 ? 2 : 0;
  return new Intl.NumberFormat(CURRENCY_LOCALE[currency] ?? "en-US", {
    style: "currency",
    currency,
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(amountMinor / units);
}

/**
 * The API stores naive UTC instants, so "2026-10-01T09:00:00" is 09:00 UTC.
 * Parsed as written, a browser in another zone reads it as *local* time and
 * every derived label lands hours out by the reader's offset - which is
 * precisely the mistake a global audience would notice first.
 */
export function utcInstant(iso: string): number {
  const hasOffset = /(?:Z|[+-]\d{2}:?\d{2})$/.test(iso);
  // A bare date ("2026-09-30") is already UTC midnight per ISO 8601; only
  // date-times need the offset made explicit.
  const normalised = iso.includes("T") && !hasOffset ? `${iso}Z` : iso;
  return new Date(normalised).getTime();
}

/**
 * How long ago an explicit UTC instant happened, in the reader's own clock.
 * Admin logs and payment feeds store the real instant, so the label has to be
 * derived from it rather than written into the record.
 */
export function relativeTime(iso: string | null | undefined): string {
  if (!iso) return "time not recorded";
  const then = utcInstant(iso);
  if (Number.isNaN(then)) return "time not recorded";
  const minutes = Math.round((Date.now() - then) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  if (days < 30) return `${days} d ago`;
  return new Date(then).toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" });
}
/**
 * Where a `?callbackUrl=` may send someone after sign-in: a path on this site,
 * nothing else. `https://evil.example`, `//evil.example` and `/\evil.example`
 * all leave the site (browsers read the last two as protocol-relative), and a
 * `javascript:` value would run script - each falls back to `fallback`.
 */
export function safeRedirectPath(raw: string | null | undefined, fallback: string): string {
  if (!raw) return fallback;
  const value = raw.trim();
  if (!value.startsWith("/") || value.startsWith("//") || value.startsWith("/\\")) return fallback;
  // Reject control characters, which some browsers strip before resolving.
  if (/[\u0000-\u001f\u007f]/.test(value)) return fallback;
  try {
    const resolved = new URL(value, "http://same-origin.invalid");
    if (resolved.origin !== "http://same-origin.invalid") return fallback;
    return resolved.pathname + resolved.search + resolved.hash;
  } catch {
    return fallback;
  }
}

/**
 * A user-supplied link that is about to be rendered as `href`: only http(s)
 * passes. Anything else - `javascript:`, `data:`, `vbscript:` - would run in
 * the viewer's session when clicked, so it renders as no link at all.
 */
export function safeHref(raw: string | null | undefined): string | undefined {
  if (!raw) return undefined;
  try {
    const url = new URL(raw.trim());
    return url.protocol === "http:" || url.protocol === "https:" ? url.href : undefined;
  } catch {
    return undefined;
  }
}
