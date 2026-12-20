import { ui, serviceName } from './ui';

export type SpokenRequest = {
  id: string; client: string; job: string; skill?: string | null;
  booking_date?: string | null; booking_time?: string | null;
  final_price: number; original_agreed_price?: number | null;
  price_approval_required?: boolean; canonical: string; cancelled?: boolean;
};

const months = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
const trades = ['Plumber','Electrician','Cleaner','Carpenter','AC repair','Painter','Mechanic','Cook','Gardener','Tailor'];

export function requestAction(row: SpokenRequest, phase?: string) {
  switch (row.canonical) {
    case 'pending': return ui('Review the request and accept or decline');
    case 'upcoming': return ui('Verify the start OTP on arrival');
    case 'work_completed': return ui('Submit Work Report');
    case 'work_reported':
      if (row.price_approval_required) return ui('Waiting for the customer to approve the new price');
      return ui(phase === 'completion' ? 'Completion OTP ready — enter code'
        : 'Verify the completion OTP after the customer approves the work');
    case 'client_confirmed': return ui('Waiting for payment');
    case 'not_completed_pending_review': return ui('Review client to finish');
    default: return '';
  }
}

export function requestSpeech(row: SpokenRequest, status: string, phase?: string, service?: string) {
  const job = service || (row.job !== 'General Service' && row.job) || row.skill || 'General Service';
  const trade = trades.find(t => t.toLowerCase() === job.trim().toLowerCase());
  const task = trade ? serviceName(trade) : job === 'General Service' ? ui(job) : job;
  // The API sends a local calendar day and wall time, not a UTC timestamp.
  const date = row.booking_date?.match(/^(\d{4})-(\d{2})-(\d{2})/);
  const month = date && months[Number(date[2])-1];
  const day = date && month ? [ui('Booking date'), String(+date[3]), ui(month), date[1]] : [ui('Date not set')];
  const clock = row.booking_time?.match(/^([01]?\d|2[0-3]):([0-5]\d)/);
  const hour = Number(clock?.[1]);
  const period = ui(hour < 12 ? 'AM' : 'PM');
  const time = clock ? [ui('Booking time'), (hour%12 || 12) + ':' + clock[2], period] : [ui('Time not set')];
  const localTime = clock ? [ui('Booking time'), String(hour%12 || 12),
    ...(Number(clock[2]) ? [String(+clock[2])] : []), period] : time;
  const price = row.price_approval_required ? row.original_agreed_price ?? row.final_price : row.final_price;
  const amount = price > 0 ? [ui('Agreed price'), '₹' + price] : [ui('Price not yet agreed')];
  const ending = [ui('Status'), status, requestAction(row, phase)].filter(Boolean);
  const text = [ui('Customer') + ': ' + row.client, ui('Requested service') + ': ' + task,
    day.join(' '), time.join(' '), amount.join(' '), ...ending].join('. ')
    .replace(/[✓✗⚠⏱🔨🔧📋👁💰📤💳⏳]/gu, '').replace(/\s+/g,' ').trim();
  // Local clips contain fixed translations and digits only. Never attempt to
  // read arbitrary personal data using a voice from a different language.
  const known = trade ?? (service ? undefined : trades.find(t => t.toLowerCase() === row.skill?.trim().toLowerCase()));
  const localText = [ui('Booking'), row.id, ...(known ? [ui('Requested service'), serviceName(known)] : []),
    ...day, ...localTime, ...amount, ...ending].join('. ');
  return { text, localText };
}
