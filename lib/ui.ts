import messages from './messages.json';
import { getAppLanguage, useI18n } from './i18n';

export const useUiLanguage = useI18n;
const catalog: Record<string, string[]> = messages;

// Source strings are the English keys. Never translate free-form user content.
export function ui(key: string, params: Record<string, string | number> = {}) {
  const lang = getAppLanguage();
  const pair = Object.prototype.hasOwnProperty.call(catalog, key) ? catalog[key] : undefined;
  const translated = lang === 'te' ? pair?.[0] : lang === 'hi' ? pair?.[1] : key;
  if (!translated && key && __DEV__) console.warn('Missing UI translation', lang);
  return (translated ?? key).replace(/\{(\w+)\}/g, (token, name) => String(params[name] ?? token));
}

export function serviceName(skill: string) {
  return /^(plumber|electrician|cleaner|carpenter|ac repair|mechanic|painter|cook|gardener|tailor)$/i.test(skill) ? displayLabel(skill) : skill;
}

const normalized = new Map(Object.keys(catalog).map(key => [key.toLowerCase(), key]));
export function displayLabel(value: string) {
  if (!value || getAppLanguage() === 'en') return value;
  const key = normalized.get(value.replace(/_/g, ' ').trim().toLowerCase());
  return key ? ui(key) : value;
}

// Only recognize fixed server templates. Captured names, job descriptions,
// reference numbers and typed reasons must stay exactly as supplied.
const patterns = Object.keys(catalog).filter(key =>
  /\{(actor|service|job|phase|reason|from|code|newPrice|role)\}|^Admin set verification|^Admin deleted service|^Worker updated profile|^Invalid OTP\.|^Please wait \{n\}|^This booking is |^Price agreed |^Final price approved |^The client paid |^Status: \{status\}/.test(key)
).sort((a,b) => b.length - a.length).map(key => {
  const fields: string[] = [];
  const pattern = key.split(/(\{\w+\})/).map(part => {
    if (!part.startsWith('{')) return part.replace(/[.*+?^$()|[\]\\]/g, '\\$&');
    const name = part.slice(1, -1);
    fields.push(name);
    if (/^(amount|newPrice|oldPrice|days|n)$/.test(name)) return '(₹?[0-9.,]+)';
    if (/^(actor|worker|id)$/.test(name)) return '(\\w+)';
    return '([\\s\\S]+?)';
  }).join('');
  return { key, fields, regex: new RegExp('^' + pattern + '$') };
});

export function localMessage(value: string): string {
  if (!value || getAppLanguage() === 'en') return value;
  if (Object.prototype.hasOwnProperty.call(catalog, value)) return ui(value);
  const end = 'Open My Bookings to inspect the photos, then tap Work Done · Give OTP to share the Completion OTP with the worker.';
  if (value.endsWith(' ' + end) && value.includes(' submitted completion proof for ')) {
    const prefix = value.slice(0, -end.length).trim();
    const split = prefix.lastIndexOf(' Proposed final price ');
    const result = split < 0 ? localMessage(prefix)
      : localMessage(prefix.slice(0, split)) + ' ' + localMessage(prefix.slice(split + 1));
    return result + ' ' + ui(end);
  }
  for (const {key, fields, regex} of patterns) {
    const match = regex.exec(value);
    if (!match) continue;
    const args: Record<string,string> = {};
    fields.forEach((field, i) => {
      const raw = match[i + 1];
      args[field] = ['verified','target','from','to','phase','status','role'].includes(field) ? displayLabel(raw)
        : (field === 'job' && raw === 'your job') || (field === 'name' && raw === 'The worker') ? ui(raw) : raw;
    });
    return ui(key, args);
  }
  return value;
}

export function localError(value: string) {
  if (!value || getAppLanguage() === 'en') return value;
  const translated = localMessage(value);
  if (translated !== value || /^[^A-Za-z]*[\u0900-\u097f\u0c00-\u0c7f]/.test(value)) return translated;
  if (/attempts reached/i.test(value)) return ui('Maximum verification attempts reached — request a new OTP');
  if (/expired|no longer active|invalidated/i.test(value) && /otp/i.test(value)) return ui('OTP is invalid or expired — request a new one');
  if (/network|failed to fetch|connection/i.test(value)) return ui('Network error');
  if (/valid email/i.test(value)) return ui('Invalid email address');
  if (/^Could not /.test(value)) {
    const short = value.split('. ')[0].replace(/\.$/, '');
    if (Object.prototype.hasOwnProperty.call(catalog, short)) return ui(short);
  }
  return ui('Please check the details and try again.');
}


// Format already validated wall-clock display strings again on language change.
export function bookingDateLabel(value: string) {
  if (value === 'Date not set') return ui(value);
  return value.replace(/\b(Today|Tomorrow|Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|AM|PM)\b/g, word => ui(word));
}
