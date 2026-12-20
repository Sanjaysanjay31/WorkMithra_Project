import type { AppLang } from './i18n';
import { playLocal } from './local-voice';

export const locales = { en: 'en-IN', te: 'te-IN', hi: 'hi-IN', kn: 'kn-IN', ta: 'ta-IN' };
type Request = { stop: () => void; done: (failed: boolean) => void };
let active: Request | undefined;

export function stopSpeaking() {
  const previous = active;
  active = undefined;
  if (previous) {
    try { previous.stop(); } catch { /* Some engines reject cancel during startup. */ }
    previous.done(false);
  }
}

export function isSpeaking() { return !!active; }

export function speakText(text: string, lang: AppLang, done: (failed: boolean) => void,
  booking?: { localText: string; onShort?: () => void }) {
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
      const stopLocal = playLocal(booking?.localText ?? text, lang, finish);
      request.stop = () => { clearTimeout(timer); stopLocal(); };
      booking?.onShort?.();
      // A suspended AudioContext may leave resume() pending under autoplay policy.
      if (booking) timer = setTimeout(() => {
        if (active !== request) return;
        try { request.stop(); } catch { /* Playback already ended. */ }
        finish(true);
      }, 60000);
    } catch { finish(true); }
  }
  try {
    const engine = window.speechSynthesis;
    const locale = locales[lang];
    const voices = engine?.getVoices() ?? [];
    const voice = voices.find(v => v.lang.replace('_', '-').toLowerCase() === locale.toLowerCase())
      ?? (booking && voices.find(v => v.lang.toLowerCase().split(/[-_]/)[0] === lang));
    if (!voice) return local();
    const message = new SpeechSynthesisUtterance(text);
    message.lang = locale;
    message.voice = voice;
    if (booking) {
      message.rate = 0.9;
      message.pitch = 1;
    }
    message.onstart = () => clearTimeout(timer);
    message.onend = () => { if (!fallback) finish(false); };
    message.onerror = local;
    request.stop = () => { clearTimeout(timer); engine.cancel(); };
    timer = setTimeout(local, 3500);
    engine.speak(message);
  } catch { local(); }
}