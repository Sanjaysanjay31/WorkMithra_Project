import React, { useEffect, useState, useRef } from 'react';
import { Platform, Pressable, StyleSheet, Text, View, ScrollView, Modal } from 'react-native';
import { APP_LANGS, useI18n } from '@/lib/i18n';
import { ui } from '@/lib/ui';
import { speakText, stopSpeaking } from '@/lib/speech';
import { getAuth } from '@/lib/api';
import { storage } from '@/lib/storage';

function Action({ label, onPress, selected, primary = false, compact }: {
  label: string; onPress: () => void; selected?: boolean; primary?: boolean; compact?: boolean;
}) {
  return <Pressable accessibilityRole="button" accessibilityState={{selected}} onPress={onPress}
    hitSlop={compact ? 3 : undefined} style={[s.action, (primary || selected) && s.primary, compact && s.compact]}>
    <Text style={{fontWeight:'700',color:primary || selected ? '#fff' : '#452485'}}>{label}</Text>
  </Pressable>;
}

export function Listen({text, bookingFallback}: {text: string; bookingFallback?: string}) {
  const [short, setShort] = useState(false);
  const {lang} = useI18n();
  const ownsSpeech = useRef(false);
  const [playing, setPlaying] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    setShort(false);
    setFailed(false);
    return () => { if (ownsSpeech.current) stopSpeaking(); };
  }, [lang, text]);
  if (Platform.OS !== 'web') return null;
  return <View style={bookingFallback ? {alignSelf:'flex-start',minHeight:44,flexDirection:'row',alignItems:'center',maxWidth:'100%'} : {flexShrink:1}}>
    <Action compact={!!bookingFallback} label={playing ? ui('Stop') : ui('Listen')} onPress={() => {
      if (playing) return stopSpeaking();
      setFailed(false);
      setShort(false);
      ownsSpeech.current = true;
      setPlaying(true);
      speakText(text, lang, error => {
        ownsSpeech.current = false;
        setPlaying(false);
        setFailed(error);
      }, bookingFallback ? {localText:bookingFallback, onShort:()=>setShort(true)} : undefined);
    }} />
    {short && !failed && playing && <Text accessibilityLabel={ui('Short audio only. Install a matching voice to hear names and custom text.')}
      style={{color:'#45376a',fontSize:12,marginLeft:6,flexShrink:1}}>{ui('Short audio')}</Text>}
    {failed && <Text accessibilityRole="alert" style={{color:'#941b28',flexShrink:1}}>{ui('Voice unavailable. Check your device voices and retry.')}</Text>}
  </View>;
}

function Languages() {
  const {lang, setLanguage} = useI18n();
  return <View style={s.row}>{APP_LANGS.slice(0,3).map(({code,label}) =>
    <Action key={code} selected={code===lang} label={label} onPress={()=>void setLanguage(code)} />)}
  </View>;
}

const customer = [
  'Search by text or voice for a local service.',
  'Compare ratings, distance, prices and verification before choosing.',
  'Book a time. Share the start OTP only when the worker arrives.',
  'Check the work and price before sharing the completion OTP. Pay and review.',
];
const worker = [
  'Add your skills, prices and working hours.',
  'Check requests, agree on a price and accept the job.',
  'At the job, verify the customer’s start OTP before working.',
  'Upload proof and the final price. Verify the completion OTP, check payment and review.',
];

export function AccessBar({path}: {path: string}) {
  const {lang} = useI18n();
  const [sharedWorker, setSharedWorker] = useState(false);
  const shared = ['/chat', '/notifications', '/complaints', '/user_profile'].includes(path);
  useEffect(() => {
    let live = true;
    if (shared) void getAuth().then(auth => { if (live) setSharedWorker(auth?.role === 'worker'); });
    return () => { live = false; };
  }, [shared, path]);
  const isWorker = shared ? sharedWorker : path.startsWith('/worker_') && path !== '/worker_info';
  const key = isWorker ? 'guide_worker_v1' : 'guide_customer_v1';
  const steps = isWorker ? worker : customer;
  const [step,setStep] = useState<number|null>(null);
  useEffect(()=>{
    if (typeof document !== 'undefined') document.documentElement.lang = lang;
    stopSpeaking();
  }, [lang,path]);
  useEffect(()=>{
    let live = true;
    setStep(null);
    if (path === '/homePage' || path === '/worker_dashboard') {
      storage.get(key).then(value=>{ if(live && !value) setStep(0); }).catch(()=>{});
    }
    return ()=>{ live=false; };
  },[key,path]);
  function finish(){
    stopSpeaking();
    setStep(null);
    void storage.set(key,'1').catch(()=>{});
  }
  return <View style={s.row}>
    <Languages />
    <Action label={ui('Guide')} onPress={()=>setStep(0)} />
    {step!==null && <Modal transparent visible onRequestClose={finish} animationType="fade">
      <View style={s.scrim}>
        <ScrollView accessibilityViewIsModal style={s.card} contentContainerStyle={{gap:16,padding:18}}>
          <Languages />
          <Text accessibilityRole="header" style={s.title}>{ui(isWorker?'Worker guide':'Customer guide')} · {step+1}/{steps.length}</Text>
          <Text accessibilityLiveRegion="polite" style={s.copy}>{ui(steps[step])}</Text>
          <Listen text={ui(steps[step])}/>
          <View style={s.row}>
            <Action label={ui('Skip')} onPress={finish}/>
            {step>0 && <Action label={ui('Back')} onPress={()=>setStep(step-1)}/>}
            <Action primary label={ui(step===steps.length-1?'Finish':'Next')} onPress={()=>step===steps.length-1?finish():setStep(step+1)}/>
          </View>
        </ScrollView>
      </View>
    </Modal>}
  </View>;
}

const s=StyleSheet.create({
  row:{flexDirection:'row',flexWrap:'wrap',justifyContent:'center',alignItems:'center',gap:4,backgroundColor:'#fff'},
  action:{minHeight:44,minWidth:44,paddingHorizontal:9,alignItems:'center',justifyContent:'center',borderRadius:12,backgroundColor:'#f3efff'},
  compact:{alignSelf:'center',minHeight:38,paddingHorizontal:7,paddingVertical:2},
  primary:{backgroundColor:'#5730a2'},
  scrim:{flex:1,backgroundColor:'rgba(18,10,42,0.66)',justifyContent:'center',alignItems:'center',padding:12},
  card:{flexGrow:0,width:'100%',maxWidth:360,maxHeight:'95%',borderRadius:20,backgroundColor:'white'},
  title:{fontWeight:'700',fontSize:21,color:'#452485'},
  copy:{fontSize:18,lineHeight:29,color:'#201935'},
});