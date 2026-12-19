import type { Language } from './quiz-text';
import { authFetch, expectJson } from '@/lib/api';

export const trades = ['Electrician', 'Plumber', 'Painter', 'Carpenter', 'Mechanic'] as const;
export type Area = {
  profession: string;
  lesson_ids: number[];
  nearby: boolean;
  area: string;
  skill: string;
  count: number;
  bookings: number;
  level: 'Very High' | 'High' | 'Moderate' | 'Low';
  average_price?: number | null;
  center: [number, number] | null;
};
export type Point = [number, number];
export type Place = { city: string; center: Point; zones: Record<string, Point> };
export type Recommendation = Omit<Area, 'level'> & { level: 'High' | 'Medium' | 'Low' };
export type Demand = {
  recommendation_status: 'ready' | 'limited' | 'location' | 'profession' | 'covered';
  courses: Record<number, string>; locations: Place[]; skills: string[];
  summary: { requests: number; bookings: number; average_price: number | null;
    top_area: string | null; top_skill: string | null; levels: Record<string, string> };
  days: number; demo: boolean; location: string; areas: Area[]; recommendations: Recommendation[] };
type QuestionText = { prompt: string; options: string[] };
export type Lesson = {
  id: number;
  revision: number;
  domain: string;
  skill: string;
  title: string;
  description: string;
  thumbnail: string;
  video_url: string;
  objectives: string[];
  youtube: string | null;
  profession: string;
  level: string;
  duration: number;
  seconds: number;
  watched: boolean;
  questions: (QuestionText & { translations?: Record<'te' | 'hi', QuestionText> })[];
  attempts: { score: number; date: string; revision: number }[];
};
export type Certificate = {
  id: string;
  lesson_id: number;
  name: string;
  title: string;
  skill: string;
  score: number;
  date: string;
};
export type Learning = { name: string; profession: string; coins: number;
  rewards: { title: string; milestone: string; coins: number; date: string }[]; lessons: Lesson[]; certificates: Certificate[] };
export type Result = { explanations: Partial<Record<Language, string>>[];  certificate_id: string | null; correct: number[]; score: number; percentage: number; passed: boolean };

export async function learningApi<T>(path: string, method = 'GET', json?: unknown) {
  return expectJson<T>(await authFetch('/learning' + path, { method, json }), 'Could not load learning data');
}

export async function loadDemand(days: number, sample = false, filters: Record<string, string> = {}): Promise<Demand> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    const query = Object.entries(filters).filter(([, value]) => value).map(([key, value]) =>
      '&' + key + '=' + encodeURIComponent(value)).join('');
    const data = await Promise.race([
      learningApi<Demand>('/demand?days=' + days + '&sample=' + sample + query),
      new Promise<never>((_, reject) => {
        timer = setTimeout(() => reject(new Error('Demand timed out. Check your connection and retry.')), 12000);
      }),
    ]);
    if (data.demo !== sample || !Array.isArray(data.areas) || !Array.isArray(data.recommendations))
      throw new Error('Unexpected demand response. Update the WorkMithra API and retry.');
    if (filters.city) {
      const point = (p: unknown) => Array.isArray(p) && p.length === 2 &&
        p.every(Number.isFinite) && Math.abs(p[0]) <= 85 && Math.abs(p[1]) <= 180;
      const place = data.locations?.find(l => l.city === filters.city);
      if (!place || !point(place.center) || !place.zones || data.days !== days ||
          data.location !== filters.city || !data.summary?.levels || !Array.isArray(data.skills) ||
          data.areas.some(a => !point(a.center) || !Number.isSafeInteger(a.count) || a.count < 1 ||
            (filters.trade && a.profession !== filters.trade))) {
        throw new Error('Invalid demand map data for this selection. Check the API version and retry.');
      }
    }
    return data;
  } finally {
    clearTimeout(timer);
  }
}

export function message(error: unknown) {
  return error instanceof Error ? error.message : 'Connection failed. Please try again.';
}
