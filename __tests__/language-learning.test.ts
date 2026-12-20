import { authFetch } from '@/lib/api';
import { aiChat, aiDetectLang, aiExtract, aiTranslate, aiTTS, asLangCode, cleanTextForSpeech,
  getOtherLanguage, saveMyLanguage } from '@/lib/ai';
import { loadDemand, message } from '@/lib/learning';

jest.mock('@/lib/api', () => ({
  authFetch: jest.fn(),
  expectJson: (res: Response) => res.json(),
}));
const request = authFetch as jest.Mock;
beforeEach(() => request.mockReset());
function respond(data: unknown, ok = true) {
  request.mockResolvedValueOnce({ok, json: async () => data});
}

it.each([['తెలుగు','te-IN'],['हिन्दी','hi-IN'],['English','en-IN'],['','en-IN'],
  ['தமிழ்','ta-IN'],['ಕನ್ನಡ','kn-IN'],['മലയാളം','ml-IN'],['ગુજરાતી','gu-IN'],
  ['বাংলা','bn-IN'],['ਪੰਜਾਬੀ','pa-IN'],['ଓଡ଼ିଆ','or-IN']])('recognizes %s locally', async (input, code) => {
  expect(await aiDetectLang(input)).toBe(code);
  expect(request).not.toHaveBeenCalled();
});

it('preserves language preferences across invalid codes and failed lookups', async () => {
  for (const value of [null, '', 'auto', 'unknown', 3, 'xx']) expect(asLangCode(value,'te-IN')).toBe('te-IN');
  expect(asLangCode(' HI-in ')).toBe('hi-IN');
  respond({preferred_language:'te-IN'});
  expect(await getOtherLanguage('4','worker')).toBe('te-IN');
  expect(request).toHaveBeenCalledWith('/workers/4');
  respond({preferredLanguage:'hi-IN'});
  expect(await getOtherLanguage('5','user')).toBe('hi-IN');
  respond({}, false);
  expect(await getOtherLanguage('6','user','te-IN')).toBe('te-IN');
  request.mockRejectedValueOnce(new Error('offline'));
  expect(await getOtherLanguage('7','worker','hi-IN')).toBe('hi-IN');
  expect(await getOtherLanguage('','user','te-IN')).toBe('te-IN');
  respond({});
  saveMyLanguage('4','worker','hi-IN');
  expect(request).toHaveBeenCalledWith('/workers/4',{method:'PUT',json:{preferred_language:'hi-IN'}});
});

it('avoids unnecessary translations and handles missing provider fields', async () => {
  expect(await aiTranslate('tap','en-IN','en-IN')).toBe('tap');
  expect(request).not.toHaveBeenCalled();
  for (const data of [{output:'నల్లా'}, {translated_text:'నల్లా'}]) {
    respond(data);
    expect(await aiTranslate('tap','en-IN','te-IN')).toBe('నల్లా');
  }
  respond({});
  expect(await aiTranslate('tap','en-IN','te-IN')).toBe('tap');
  respond({domain:'Plumber'});
  expect(await aiExtract('tap','domain')).toEqual({domain:'Plumber'});
  respond({reply:'Ready'});
  expect(await aiChat('Hello')).toBe('Ready');
});

it('reports provider failures and removes formatting before speech', async () => {
  expect(cleanTextForSpeech('Sentence 1: **Tap**\n- _fixed_')).toBe('Tap fixed');
  await expect(aiTTS('  ')).rejects.toThrow('No text');
  respond({},false);
  await expect(aiTTS('tap','te-IN')).rejects.toThrow('tts failed');
  respond({},false);
  await expect(aiExtract('tap','domain')).rejects.toThrow('extract failed');
  respond({},false);
  await expect(aiTranslate('tap','en-IN','te-IN')).rejects.toThrow('translate failed');
  respond({detail:'Provider offline'},false);
  await expect(aiChat('Hello')).rejects.toThrow('Provider offline');
});

it('keeps example demand separate from actual demand and validates map coordinates', async () => {
  const city = 'Example City';
  const data = {demo:false, areas:[{center:[17,78], count:2, profession:'Painter'}],
    recommendations:[], locations:[{city,center:[17,78],zones:[]}], days:30,
    location:city, summary:{levels:{}}, skills:[]};
  respond(data);
  expect(await loadDemand(30,false,{city, trade:'Painter'})).toEqual(data);
  expect(request.mock.calls[0][0]).toContain('city=Example%20City');
  respond(data);
  await expect(loadDemand(30,true)).rejects.toThrow('Unexpected demand');
  for (const invalid of [{days:90}, {areas:[{center:[17,200]}]}, {locations:[]}]) {
    respond({...data,...invalid});
    await expect(loadDemand(30,false,{city})).rejects.toThrow('Invalid demand');
  }
  expect(message(new Error('offline'))).toBe('offline');
  expect(message(null)).toContain('Connection failed');
});
