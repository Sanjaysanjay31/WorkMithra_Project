"""Rebuild the local web clips. Requires espeakng-loader 0.2.4 and ffmpeg."""
import ctypes as c
import json
import re
import subprocess
from pathlib import Path
import espeakng_loader as esp

ROOT = Path(__file__).resolve().parents[1]
messages = json.loads((ROOT / 'lib/messages.json').read_text(encoding='utf8'))
engine = esp.load_library()
rate = engine.espeak_Initialize(2, 0, str(Path(esp.get_data_path()).parent).encode(), 0)
if rate <= 0:
    raise RuntimeError('Failed to initialize eSpeak NG')
samples = bytearray()


@c.CFUNCTYPE(c.c_int, c.c_void_p, c.c_int, c.c_void_p)
def collect(ptr, size, events):
    if ptr:
        samples.extend(c.string_at(ptr, 2 * size))
    return 0


engine.espeak_SetSynthCallback(collect)
keys = [
    'Work in progress ✓', 'Work completed — review proof & give OTP', 'Work marked as complete ✓',
    'Completion OTP ready — enter code', 'Start OTP ready', 'Booking cancelled',
    'Worker', 'Available', 'Worker unavailable', 'Verified', 'Not verified', 'Booked',
    'New booking request', 'Payment successful ✓', 'Notifications', 'Booking', 'Price agreed ✓',
    'Share the start OTP only after arrival.',
    'Check the work and amount before sharing the completion OTP.',
    'Accepted · Verify arrival with Start OTP', 'Proof submitted · Verify Completion OTP',
    'Could not load workers. Check your connection and try again.',
    'Workers found: {count}', 'Received ₹{amount}', '{distance} km',
]
for filename in ('app/bookings.tsx', 'app/worker_bookings.tsx'):
    keys.extend(re.findall(r'label: ui\("([^"]+)"\)', (ROOT / filename).read_text(encoding='utf8')))
notifications = (ROOT / 'app/notifications.tsx').read_text(encoding='utf8')
keys.extend(re.findall(r"^  \['\w+', '([^']+)'\],", notifications, re.M))
guide = (ROOT / 'components/access.tsx').read_text(encoding='utf8')
keys.extend(re.findall(r"^  '(.+)',$", guide, re.M))
# Worker Requests fallback. Keep customer names and notes out of the recordings.
keys.extend(['Voice alerts enabled', 'Requested service', 'Booking date', 'Booking time', 'Time not set',
 'Price not yet agreed', 'Waiting for the customer to approve the new price',
 'Verify the completion OTP after the customer approves the work',
 'Verify the start OTP on arrival', 'Review the request and accept or decline', 'Rating submitted',
 'Waiting for payment', 'Customer', 'Booking', 'Status', 'Agreed price', 'Date not set',
 'General Service', 'Submit Work Report', 'Review client to finish', 'Booking declined',
 'Booking accepted ✓', 'Plumber', 'Electrician', 'Painter', 'Cleaner', 'Cook', 'Gardener',
 'Carpenter', 'Tailor', 'Mechanic', 'AC repair', 'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul',
 'Aug', 'Sep', 'Oct', 'Nov', 'Dec', 'AM', 'PM'])
# Only fixed app copy and numbers are synthesized. No personal data or OTPs.
for index, lang in enumerate(('en', 'te', 'hi')):
    if engine.espeak_SetVoiceByName(lang.encode()) != 0:
        raise RuntimeError(lang)
    engine.espeak_SetParameter(1, 147, 0)
    clips = {}
    for key in keys:
        value = messages[key][index - 1] if index else key
        for part in re.split(r'₹?\{\w+\}', value):
            if part.strip():
                clips[part.strip()] = part.strip()
    clips.update({str(n): str(n) for n in range(100)})
    clips.update({str(n * 100): str(n * 100) for n in range(1, 10)})
    clips.update({
        'currency': ['rupees', 'రూపాయలు', 'रुपये'][index],
        'decimal': ['point', 'పాయింట్', 'दशमलव'][index],
        'thousand': ['thousand', 'వేలు', 'हज़ार'][index],
        'lakh': ['lakh', 'లక్షలు', 'लाख'][index],
        'crore': ['crore', 'కోట్లు', 'करोड़'][index],
    })
    data = bytearray()
    spans = {}
    for key, text in clips.items():
        text = re.sub(r'[^\w\s.,:!?\u0900-\u097f\u0c00-\u0c7f]', ' ', text)
        text = text.replace('OTP', ['O T P', 'ఓ టీ పీ', 'ओ टी पी'][index])
        buf = text.encode()
        samples.clear()
        if engine.espeak_Synth(buf, len(buf) + 1, 0, 1, 0, 1, None, None) or not samples:
            raise RuntimeError(key)
        # Trim long trailing pauses before joining number fragments.
        while len(samples) > 4410 and not any(samples[-882:]):
            del samples[-882:]
        samples.extend(bytes(3528))
        spans[key] = [len(data) // 2, len(samples) // 2]
        data.extend(samples)
    out = ROOT / 'public' / ('wm-' + lang)
    out.parent.mkdir(exist_ok=True)
    subprocess.run(['ffmpeg','-loglevel','error','-y','-f','s16le','-ar',str(rate),'-ac','1',
                    '-i','pipe:0','-b:a','40k',str(out.with_suffix('.mp3'))],input=data,check=True)
    out.with_suffix('.json').write_text(json.dumps(dict(rate=rate, spans=spans), ensure_ascii=False), encoding='utf8')
    print(lang, len(spans), 'clips')
