import { clsx, type ClassValue } from 'clsx';
import { twMerge } from 'tailwind-merge';

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function formatIstTime(isoDate: string, timezone = 'Asia/Kolkata'): string {
  try {
    return new Intl.DateTimeFormat('en-IN', {
      timeZone: timezone,
      day: '2-digit',
      month: 'short',
      hour: '2-digit',
      minute: '2-digit',
      hour12: true,
    }).format(new Date(isoDate));
  } catch {
    return isoDate;
  }
}

export function formatUtcTime(isoDate: string): string {
  try {
    const d = new Date(isoDate);
    if (Number.isNaN(d.getTime())) return isoDate;
    return d.toISOString().replace('T', ' ').slice(0, 16) + ' UTC';
  } catch {
    return isoDate;
  }
}

/**
 * Format an ISO UTC timestamp as YYYY-MM-DDTHH:mm strictly in Asia/Kolkata (IST, UTC+05:30).
 */
export function formatIstDateTimeInput(isoDate: string): string {
  try {
    const d = new Date(isoDate);
    if (Number.isNaN(d.getTime())) return '';
    const parts = new Intl.DateTimeFormat('en-CA', {
      timeZone: 'Asia/Kolkata',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    }).formatToParts(d);
    const get = (type: string) => parts.find((p) => p.type === type)?.value || '00';
    const hour = get('hour') === '24' ? '00' : get('hour');
    return `${get('year')}-${get('month')}-${get('day')}T${hour}:${get('minute')}`;
  } catch {
    return '';
  }
}

/**
 * Interpret a datetime-local string (YYYY-MM-DDTHH:mm) as Asia/Kolkata (IST, UTC+05:30)
 * regardless of the user's browser timezone, and convert it to a UTC ISO-8601 string.
 */
export function istInputToUtcIso(value: string): string | null {
  const trimmed = (value || '').trim();
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(trimmed)) return null;
  const parsed = new Date(`${trimmed}:00+05:30`);
  if (Number.isNaN(parsed.getTime())) return null;
  return parsed.toISOString();
}

export function getDefaultIstInputValue(minutesAhead = 30): string {
  const target = new Date(Date.now() + minutesAhead * 60_000);
  // Round up to nearest 5 minutes for neat scheduling UX
  const ms = 5 * 60_000;
  const rounded = new Date(Math.ceil(target.getTime() / ms) * ms);
  return formatIstDateTimeInput(rounded.toISOString());
}

export function labelVerification(status: string): string {
  const map: Record<string, string> = {
    unverified: 'Unverified',
    single_source: 'Single source',
    multiple_sources: 'Multiple sources',
    conflicting_reports: 'Conflicting reports',
    needs_human_review: 'Needs human review',
    approved: 'Approved',
  };
  return map[status] ?? status;
}
