/** Email addresses in the browser (Week 13): the server's rules (backend app/domain/email.py), so a
 * mistake shows while typing, plus a hint for common slips ("gmial.com" -> "gmail.com"). The server
 * checks again; the only real proof is the code or link that arrives. */

const LOCAL = /^[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*$/;
const LABEL = /^[a-z0-9¡-￿](?:[a-z0-9¡-￿-]{0,61}[a-z0-9¡-￿])?$/;
const TLD = /^(?:[a-z¡-￿]{2,63}|xn--[a-z0-9-]{1,59})$/;

export const COMMON_DOMAINS = [
  "gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "yahoo.in", "outlook.com", "hotmail.com",
  "live.com", "msn.com", "icloud.com", "me.com", "rediffmail.com", "protonmail.com", "proton.me",
  "zoho.com", "zohomail.in", "aol.com",
];

export function normalizeEmail(raw: string): string {
  return raw.trim().normalize("NFC").toLowerCase();
}

/** null when the address could be right; else what is wrong, in the server's words. */
export function emailProblem(raw: string): string | null {
  const email = normalizeEmail(raw);
  if (!email) return "Enter an email address";
  if (/\s/.test(email)) return "An email address has no spaces";
  const parts = email.split("@");
  if (parts.length !== 2) return "An email address has exactly one @, like name@shop.in";
  const [local, domain] = parts;
  if (!local) return "Something is missing before the @";
  if (!domain) return "Something is missing after the @, like gmail.com";
  if (local.length > 64) return "The part before @ can have at most 64 characters";
  if (!LOCAL.test(local)) {
    return "The part before @ can have letters, digits and . _ - + (no dot at the start or end, and not two dots in a row)";
  }
  if (domain.startsWith("[") || /^[0-9.]+$/.test(domain)) return "Use a domain name after the @, not an IP address";
  const labels = domain.split(".");
  if (labels.length < 2 || !labels.every((l) => LABEL.test(l))) return "The part after @ should look like gmail.com or shop.co.in";
  if (!TLD.test(labels[labels.length - 1])) return "The part after @ should end like .com, .in or .co.in";
  if (email.length > 254) return "An email address can have at most 254 characters";
  return null;
}

/** Damerau-Levenshtein (optimal string alignment), as on the server. */
function distance(a: string, b: string): number {
  const d: number[][] = Array.from({ length: a.length + 1 }, (_, i) => [i, ...Array<number>(b.length).fill(0)]);
  for (let j = 0; j <= b.length; j++) d[0][j] = j;
  for (let i = 1; i <= a.length; i++) {
    for (let j = 1; j <= b.length; j++) {
      const cost = a[i - 1] === b[j - 1] ? 0 : 1;
      d[i][j] = Math.min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + cost);
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) d[i][j] = Math.min(d[i][j], d[i - 2][j - 2] + 1);
    }
  }
  return d[a.length][b.length];
}

/** "meena@gmial.com" -> "meena@gmail.com"; null when nothing common is close (or it is exact). */
export function suggestEmail(raw: string): string | null {
  const email = normalizeEmail(raw);
  const parts = email.split("@");
  if (parts.length !== 2 || !parts[0] || !parts[1] || COMMON_DOMAINS.includes(parts[1])) return null;
  let best = COMMON_DOMAINS[0];
  for (const d of COMMON_DOMAINS) if (distance(parts[1], d) < distance(parts[1], best)) best = d;
  const limit = parts[1].length <= 6 ? 1 : 2;
  return distance(parts[1], best) <= limit ? `${parts[0]}@${best}` : null;
}
