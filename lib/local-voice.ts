import type { AppLang } from './i18n';

type Index = { rate: number; spans: Record<string, [number, number]> };
type Voice = Index & { audio: AudioBuffer };
let context: AudioContext | undefined;
let cached: { lang: AppLang; promise: Promise<Voice> } | undefined;

// Indian grouping keeps 450, 12,500 and 1,25,000 understandable in short results.
function amountParts(value: string): string[] {
  const [whole, fraction] = value.split('.');
  let n = Number(whole);
  const parts: string[] = [];
  if (n > 999999999) parts.push(...whole);
  else {
    for (const [unit, key] of [[10000000, 'crore'], [100000, 'lakh'], [1000, 'thousand']] as const) {
      const count = Math.floor(n / unit);
      if (count) parts.push(String(count), key);
      n %= unit;
    }
    if (n >= 100) parts.push(String(n - n % 100));
    if (n % 100 || !parts.length) parts.push(String(n % 100));
  }
  if (fraction) parts.push('decimal', ...fraction);
  return parts;
}

export function clipKeys(text: string, spans: Index['spans']) {
  const result: string[] = [];
  for (const phrase of text.split(/\. (?=\S)/)) {
    // Full sentences in the guide may contain a period followed by a space.
    if (Object.prototype.hasOwnProperty.call(spans, text)) return [text];
    if (!phrase || phrase === '—') continue;
    for (const part of phrase.split(/(₹?\d+(?:\.\d+)?)/).map(s => s.trim()).filter(Boolean)) {
      if (/^₹?\d/.test(part)) {
        result.push(...amountParts(part.replace('₹', '')));
        if (part.startsWith('₹')) result.push('currency');
      } else result.push(part);
    }
  }
  if (!result.length || result.some(k => !Object.prototype.hasOwnProperty.call(spans, k))) {
    throw new Error('No recording for this announcement');
  }
  return result;
}

async function loadVoice(lang: AppLang, ctx: AudioContext): Promise<Voice> {
  const base = '/wm-' + lang;
  const [index, file] = await Promise.all([fetch(base + '.json'), fetch(base + '.mp3')]);
  if (!index.ok || !file.ok) throw new Error('Voice download failed');
  const data: Index = await index.json();
  const audio = await ctx.decodeAudioData(await file.arrayBuffer());
  return { ...data, audio };
}

// Retain only the last requested language. No text or personal data leaves the page.
export function playLocal(text: string, lang: AppLang, finish: (error: boolean) => void) {
  const ctx = context ??= new AudioContext({sampleRate: 22050});
  const playing: AudioBufferSourceNode[] = [];
  let cancelled = false;
  const resume = ctx.resume();
  if (cached?.lang !== lang) cached = { lang, promise: loadVoice(lang, ctx) };
  const voice = cached;
  Promise.all([resume, voice.promise]).then(([, pack]) => {
    if (cancelled) return;
    const keys = clipKeys(text, pack.spans);
    let at = ctx.currentTime + 0.03;
    for (const key of keys) {
      const [start, length] = pack.spans[key];
      const source = ctx.createBufferSource();
      playing.push(source);
      source.buffer = pack.audio;
      source.connect(ctx.destination);
      source.start(at, start / pack.rate, length / pack.rate);
      at += length / pack.rate;
    }
    playing[playing.length - 1].onended = () => { if (!cancelled) finish(false); };
  }).catch(() => {
    if (cached === voice) cached = undefined;
    if (!cancelled) finish(true);
  });
  return () => {
    cancelled = true;
    playing.forEach(source => { source.onended = null; source.stop(); source.disconnect(); });
  };
}