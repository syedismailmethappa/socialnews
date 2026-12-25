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
