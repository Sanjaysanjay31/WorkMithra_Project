import type { AppLang } from './i18n';
import { playLocal } from './local-voice';

export const locales = { en: 'en-IN', te: 'te-IN', hi: 'hi-IN', kn: 'kn-IN', ta: 'ta-IN' };
type Request = { stop: () => void; done: (failed: boolean) => void };
let active: Request | undefined;

export function stopSpeaking() {
  const previous = active;
  active = undefined;
  if (previous) {
    previous.stop();
    previous.done(false);
  }
}

export function speakText(text: string, lang: AppLang, done: (failed: boolean) => void) {
  stopSpeaking();
  if (!text.trim()) return done(true);
  const request: Request = {stop: () => {}, done};
  active = request;
  let fallback = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  function finish(failed: boolean) {
    if (active !== request) return;
    clearTimeout(timer);
    active = undefined;
    done(failed);
  }
  function local() {
    if (active !== request || fallback) return;
    fallback = true;
    clearTimeout(timer);
    try {
      request.stop();
      if (!['en','te','hi'].includes(lang) || typeof AudioContext === 'undefined') return finish(true);
      request.stop = playLocal(text, lang, finish);
    } catch { finish(true); }
  }
  try {
    const engine = window.speechSynthesis;
    const locale = locales[lang];
    const voice = engine?.getVoices().find(v => v.lang.replace('_', '-').toLowerCase() === locale.toLowerCase());
    if (!voice) return local();
    const message = new SpeechSynthesisUtterance(text);
    message.lang = locale;
    message.voice = voice;
    message.onstart = () => clearTimeout(timer);
    message.onend = () => { if (!fallback) finish(false); };
    message.onerror = local;
    request.stop = () => { clearTimeout(timer); engine.cancel(); };
    timer = setTimeout(local, 3500);
    engine.speak(message);
  } catch { local(); }
}