import { clsx, type ClassValue } from 'clsx';
import { twMerge } from 'tailwind-merge';

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

// <img>/<video> 등 axios 인터셉터를 거치지 않는 미디어 요청용 절대 URL 빌더.
// Vercel 배포 시 상대 경로는 Vercel 도메인에 매핑돼 BE 에 닿지 않아 NO_SIGNAL 도 받지 못함.
export function mediaUrl(path: string): string {
  const base = import.meta.env.VITE_API_URL ?? '';
  return `${base}${path}`;
}
