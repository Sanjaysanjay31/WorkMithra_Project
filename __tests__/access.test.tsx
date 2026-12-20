import React from 'react';
import { act, fireEvent, render, waitFor } from '@testing-library/react-native';
import { AccessBar } from '@/components/access';
import { getAppLanguage, initI18n, setAppLanguage } from '@/lib/i18n';
import { storage } from '@/lib/storage';
import { speakText, stopSpeaking } from '@/lib/speech';
import { clipKeys } from '@/lib/local-voice';
import te from '../public/wm-te.json';
import hi from '../public/wm-hi.json';
import en from '../public/wm-en.json';
import { ui, displayLabel, localMessage, localError } from '@/lib/ui';
import messages from '@/lib/messages.json';

jest.mock('@/lib/storage', () => ({ storage: { get: jest.fn(), set: jest.fn() } }));

beforeEach(async () => {
  jest.clearAllMocks();
  jest.mocked(storage.get).mockResolvedValue(null);
  jest.mocked(storage.set).mockResolvedValue(undefined);
  await setAppLanguage('en');
});

it('loads the language after reopening and switches without a restart', async () => {
  jest.mocked(storage.get).mockResolvedValueOnce('te');
  await initI18n();
  expect(ui('Login')).toBe('లాగిన్');
  const view = render(<AccessBar path="/login" />);
  fireEvent.press(view.getByText('हिन्दी'));
  expect(view.getByText('गाइड')).toBeTruthy();
  expect(storage.set).toHaveBeenCalledWith('app_ui_language', 'hi');
  expect(getAppLanguage()).toBe('hi');
  expect(ui('Workers found: {count}', {count:3})).toContain('3');
});

it('keeps both translations and their parameters in sync', () => {
  const tokens = (s: string) => s.match(/\{\w+\}/g)?.sort() ?? [];
  for (const [key,pair] of Object.entries(messages)) {
    expect(pair).toHaveLength(2);
    pair.forEach(value => {
      expect(value.trim()).toBeTruthy();
      expect(tokens(value)).toEqual(tokens(key));
    });
  }
  expect(messages.Retry[0]).toBe('మళ్లీ ప్రయత్నించండి');
  expect(messages['6-digit Completion OTP'][1]).toContain('समापन');
});

it('supports first run, translation, next, back, skip and replay', async () => {
  const view = render(<AccessBar path="/homePage" />);
  await view.findByText('Customer guide · 1/4');
  fireEvent.press(view.getByText('Next'));
  expect(view.getByText('Customer guide · 2/4')).toBeTruthy();
  fireEvent.press(view.getByText('Back'));
  await act(async()=>{await setAppLanguage('te');});
  expect(view.getByText('కస్టమర్ గైడ్ · 1/4')).toBeTruthy();
  fireEvent.press(view.getByText('దాటండి'));
  expect(storage.set).toHaveBeenCalledWith('guide_customer_v1','1');
  expect(view.queryByText('దాటండి')).toBeNull();
  fireEvent.press(view.getByText('గైడ్'));
  expect(view.getByText('దాటండి')).toBeTruthy();
});

it('completes the worker guide and remembers the choice', async () => {
  const view = render(<AccessBar path="/worker_dashboard" />);
  await view.findByText('Worker guide · 1/4');
  for(let i=0;i<3;i++) fireEvent.press(view.getByText('Next'));
  fireEvent.press(view.getByText('Finish'));
  expect(storage.set).toHaveBeenCalledWith('guide_worker_v1','1');
  view.unmount();
  jest.mocked(storage.get).mockResolvedValue('1');
  const returning = render(<AccessBar path="/worker_dashboard" />);
  await waitFor(()=>expect(storage.get).toHaveBeenCalledTimes(2));
  expect(returning.queryByText('Skip')).toBeNull();
});

it.each(['en','te','hi'] as const)('selects %s-IN, cancels overlap and handles missing voices', lang => {
  const engine = {speak:jest.fn(),cancel:jest.fn(),getVoices:jest.fn(()=>[{lang:lang+'-IN'}])};
  const done = jest.fn();
  Object.assign(globalThis,{speechSynthesis:engine,SpeechSynthesisUtterance:class {constructor(public text:string){}}});
  speakText('test',lang,done);
  expect(engine.speak.mock.calls[0][0].lang).toBe(lang+'-IN');
  speakText('next',lang,done);
  expect(engine.cancel).toHaveBeenCalledTimes(1);
  stopSpeaking();
  expect(engine.cancel).toHaveBeenCalledTimes(2);
  engine.getVoices.mockReturnValue([]);
  speakText('test',lang,done);
  expect(done).toHaveBeenLastCalledWith(true);
  expect(engine.speak).toHaveBeenCalledTimes(2);
});
it.each(['te', 'hi'] as const)('localizes server events, retaining user data in %s', async lang => {
  await setAppLanguage(lang);
  const body = localMessage('Ravi verified the Completion OTP for Repair tap. Complete payment of ₹450 to finish and unlock reviews.');
  expect(body).toContain('Ravi');
  expect(body).toContain('Repair tap');
  expect(body).toContain('₹450');
  expect(body).not.toContain('verified');
  expect(localMessage('Your account is suspended for 5 days. Reason: Custom note')).toContain('Custom note');
  expect(localMessage('Status: Under Review — Test')).toContain(displayLabel('under_review'));
  expect(localMessage('My personal text')).toBe('My personal text');
  expect(localError('Invalid OTP. 2 attempts remaining.')).toBe(ui('Invalid OTP. {n} attempts remaining.', {n:2}));
  expect(localError('Unexpected response')).toBe(ui('Please check the details and try again.'));
});

it.each(['te', 'hi', 'en'] as const)('has playable %s clips for results, prices, distances and OTP instructions', async lang => {
  await setAppLanguage(lang);
  const pack = {te, hi, en}[lang];
  for (const text of [ui('Workers found: {count}', {count: 27}),
    ui('Received ₹{amount}', {amount: 125450.5}),
    [ui('Available'),ui('Verified'),ui('{distance} km',{distance:'3.2'})].join('. '),
    ui('Share the start OTP only after arrival.'), ui('Check the work and amount before sharing the completion OTP.')]) {
    expect(clipKeys(text, pack.spans as unknown as Record<string,[number,number]>).length).toBeGreaterThan(0);
  }
});
