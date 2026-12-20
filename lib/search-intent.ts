export type SearchHints = { budget?: string; radius?: string; date?: string; time?: string };

function isoDay(date: Date) {
  return [date.getFullYear(), String(date.getMonth()+1).padStart(2, '0'),
    String(date.getDate()).padStart(2, '0')].join('-');
}

// Only suggest explicit constraints. Keep the original filters until confirmed.
export function parseHints(text: string, today = new Date()): SearchHints {
  const hints: SearchHints = {};
  const amount = /(?:₹|rs\.?|budget(?: is)?|బడ్జెట్|बजट)\s*(\d+)(?!\d|[.,]\d)/i.exec(text)
    ?? /(?:^|\s)(\d+)\s*(?:rupees|రూపాయ|रुपये)/i.exec(text);
  const distance = /(?:^|\s)(\d+(?:\.\d+)?)\s*(?:km\b|kilomet(?:er|re)s?\b|కి\.?మీ|किमी)/i.exec(text);
  if (amount && +amount[1] > 0 && +amount[1] <= 10000000) hints.budget = amount[1];
  if (distance && +distance[1] > 0 && +distance[1] <= 100) hints.radius = distance[1];
  const day = text.match(/\b\d{4}-\d\d-\d\d\b/)?.[0];
  if (day && isoDay(new Date(day+'T12:00:00')) === day && day >= isoDay(today)) hints.date = day;
  else if (/\btomorrow\b|రేపు|(?:^|\s)कल(?:\s|$)/i.test(text)) {
    const next = new Date(today);
    next.setDate(next.getDate()+1);
    hints.date = isoDay(next);
  } else if (/\btoday\b|ఈరోజు|आज/i.test(text)) hints.date = isoDay(today);
  const clock = text.match(/\b(0?[1-9]|1[0-2])(?::([0-5]\d))?\s*(am|pm)\b/i);
  if (clock) {
    const hour = +clock[1] % 12 + (clock[3].toLowerCase() === 'pm' ? 12 : 0);
    hints.time = String(hour).padStart(2, '0') + ':' + (clock[2] ?? '00');
  } else {
    const military = text.match(/\b([01]?\d|2[0-3]):([0-5]\d)\b/);
    if (military) hints.time = military[0].padStart(5, '0');
  }
  return hints;
}

const domains = ['Plumber','Electrician','Carpenter','Painter','AC Repair','Mechanic','Cleaner','Cook','Gardener','Tailor'];

export function domainOptions(skills: string[]) {
  const extras = skills.flatMap(s => s.split(/[,;/|]/)).map(s => s.trim())
    .filter(s => /^[\p{L}\p{M} -]{2,32}$/u.test(s));
  const known = new Map<string,string>();
  for (const skill of [...domains, ...extras]) {
    if (!known.has(skill.toLowerCase())) known.set(skill.toLowerCase(), skill);
    if (known.size >= 16) break;
  }
  return known;
}
