import React from 'react';
import {act, fireEvent, render} from '@testing-library/react-native';
import {Platform} from 'react-native';
import {setAppLanguage} from '@/lib/i18n';
import {ui} from '@/lib/ui';
import {clipKeys} from '@/lib/local-voice';
import {requestSpeech} from '@/lib/worker-request-speech';
import {WorkerVoiceAlerts} from '@/components/worker-voice-alerts';
import {speakText,stopSpeaking} from '@/lib/speech';
import en from '../public/wm-en.json';
import te from '../public/wm-te.json';
import hi from '../public/wm-hi.json';

jest.mock('@/lib/storage',()=>({storage:{set:jest.fn()}}));
jest.mock('expo-router',()=>({useFocusEffect:(fn:()=>void)=>jest.requireActual('react').useEffect(fn,[fn])}));
jest.mock('@/lib/speech',()=>({speakText:jest.fn(),stopSpeaking:jest.fn(),isSpeaking:()=>false}));

const row = {id:'432', cancelled:false, client:'Sample Customer', job:'Plumber', booking_date:'2027-01-09',
  booking_time:'14:30:00', final_price:450, canonical:'work_reported'};
const states:Record<string,string> = {
  pending:'⏳ Pending', upcoming:'✓ Accepted', in_progress:'🔨 Work in Progress',
  work_completed:'🔧 Work marked complete', work_reported:'📋 Report submitted',
  client_confirmed:'👁 Client confirmed', payment_completed:'💰 Payment done',
  payment_proof_submitted:'📤 Proof submitted', not_completed_pending_review:'⏱ Not completed · review pending',
  completed:'✓ Completed', rejected:'✗ Rejected', unpaid:'⚠ Unpaid', not_completed:'⏱ Not completed',
  rated:'Rating submitted', awaiting_payment:'💳 Awaiting payment',
};
const original = Platform.OS;
afterEach(()=>{Object.assign(Platform,{OS:original});jest.clearAllMocks();});

it.each(['en','te','hi'] as const)('builds full %s booking speech and resolves every local clip',async lang=>{
  await setAppLanguage(lang);
  const spans = {en,te,hi}[lang].spans as unknown as Record<string,[number,number]>;
  for (const [canonical,key] of Object.entries(states)) {
    const {text,localText} = requestSpeech({...row,canonical},ui(key));
    for (const value of [row.client, ui('Plumber'), '9 '+ui('Jan')+' 2027','2:30',ui('PM'),'₹450']) {
      expect(text).toContain(value);
    }
    if (lang !== 'en') expect(text).not.toMatch(/Requested service|Booking date|Agreed price|Status/);
    expect(clipKeys(localText,spans).length).toBeGreaterThan(10);
  }
  const otp = requestSpeech(row,ui(states.work_reported),'completion');
  expect(otp.text).toContain(ui('Completion OTP ready — enter code'));
  expect(clipKeys(otp.localText,spans)).toContain('400');
  const pending = requestSpeech({...row,original_agreed_price:325,price_approval_required:true},
    ui(states.work_reported),'completion');
  expect(pending.text).toContain('₹325');
  expect(pending.text).not.toContain('₹450');
  expect(pending.text).toContain(ui('Waiting for the customer to approve the new price'));
  expect(clipKeys(pending.localText,spans)).toContain('300');
  const fresh = requestSpeech({...row,client:'Other',canonical:'pending',final_price:0,
    booking_date:null,booking_time:null},ui(states.pending),undefined,'Painter');
  expect(fresh.text).toContain(ui('Painter'));
  expect(fresh.text).not.toContain(row.client);
  expect(fresh.text).toContain(ui('Price not yet agreed'));
  expect(clipKeys(fresh.localText,spans)).toContain(ui('Time not set'));
});

it('only announces new transitions after opt-in, in the current language, across rerenders and refresh',async()=>{
  Object.assign(Platform,{OS:'web'});
  const store = new Map<string,string>();
  const previousDoc = globalThis.document;
  const previousStorage = globalThis.sessionStorage;
  Object.assign(globalThis,{document:{hidden:false},sessionStorage:{
    getItem:(key:string)=>store.get(key), setItem:(key:string,value:string)=>store.set(key,value)}});
  try {
    await setAppLanguage('en');
    const alert = (rows:(typeof row)[], ready=false) => <WorkerVoiceAlerts rows={rows} worker="17" paid={new Set()}
      otp={ready ? {'432':{phase:'completion',expiresAt:'2027-01-09T12:30:00Z'}}:{}}
      label={item=>ui(states[item.canonical])}/>;
    const view = render(alert([row]));
    expect(speakText).not.toHaveBeenCalled();
    fireEvent.press(view.getByLabelText('Enable voice alerts'));
    expect(speakText).toHaveBeenCalledTimes(1);
    await act(async()=>{await setAppLanguage('te');});
    const next = {...row,cancelled:false,id:'433',canonical:'pending'};
    view.rerender(alert([row,next]));
    expect(jest.mocked(speakText).mock.calls.at(-1)?.[0]).toEqual('కొత్త బుకింగ్ అభ్యర్థన');
    view.rerender(alert([{...row},{...next}]));
    expect(speakText).toHaveBeenCalledTimes(2);
    await act(async()=>{await setAppLanguage('hi');});
    view.rerender(alert([row,next],true));
    expect(jest.mocked(speakText).mock.calls.at(-1)?.[0]).toEqual('समापन OTP तैयार — कोड भरें');
    view.rerender(alert([row,next],true));
    expect(speakText).toHaveBeenCalledTimes(3);
    view.unmount();
    const refreshed = render(alert([row,next],true));
    expect(speakText).toHaveBeenCalledTimes(3);
    fireEvent.press(refreshed.getByLabelText(ui('Enable voice alerts')));
    refreshed.rerender(alert([row,{...next,canonical:'upcoming'}],true));
    expect(jest.mocked(speakText).mock.calls.at(-1)?.[0]).toContain(ui('Verify the start OTP on arrival'));
    refreshed.rerender(alert([row,{...next,canonical:'rejected',cancelled:true}],true));
    expect(jest.mocked(speakText).mock.calls.at(-1)?.[0]).toBe(ui('Booking cancelled'));
    fireEvent.press(refreshed.getByLabelText(ui('Disable voice alerts')));
    expect(stopSpeaking).toHaveBeenCalled();
    refreshed.unmount();
  } finally {
    Object.assign(globalThis,{document:previousDoc,sessionStorage:previousStorage});
  }
});
