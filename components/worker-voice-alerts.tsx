import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Platform, Pressable, Text, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { useFocusEffect } from 'expo-router';
import { useUiLanguage, ui } from '@/lib/ui';
import { isSpeaking, speakText, stopSpeaking } from '@/lib/speech';
import { requestAction, type SpokenRequest } from '@/lib/worker-request-speech';

type Props<T extends SpokenRequest> = {
  worker: string;
  rows: T[];
  paid: Set<string>;
  otp: Record<string, { phase: string; expiresAt: string }>;
  label: (row: T) => string;
};

export function WorkerVoiceAlerts<T extends SpokenRequest>({worker, rows, paid, otp, label}: Props<T>) {
  const {lang} = useUiLanguage();
  const [enabled, setEnabled] = useState(false);
  const [failed, setFailed] = useState(false);
  const previous = useRef(new Map<string,string>());
  const owns = useRef(false);
  const pending = useRef(new Map<string,string>());
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  const reset = useCallback(() => {
    clearTimeout(timer.current);
    pending.current.clear();
    if (owns.current) stopSpeaking();
  }, []);
  useFocusEffect(useCallback(() => {
    return () => { reset(); setEnabled(false); };
  }, [reset]));
  useEffect(() => {
    setFailed(false);
    return reset;
  }, [lang, reset]);

  useEffect(() => {
    if (Platform.OS !== 'web' || typeof document === 'undefined') return;
    // Snapshot even while disabled. A refresh, tab change or language switch
    // must never replay the inbox. Only newly observed transitions can speak.
    const before = previous.current;
    const next = new Map<string,string>();
    for (const row of rows) {
      const code = otp[row.id];
      const phase = row.canonical === 'work_reported' && !row.price_approval_required && code?.phase === 'completion'
        ? code.expiresAt : '';
      const state = [row.canonical, !!row.price_approval_required, phase, row.canonical === 'awaiting_payment' && paid.has(row.id)].join('|');
      next.set(row.id, state);
      if (!enabled || !worker || before.get(row.id) === state || document.hidden) continue;
      if (!before.has(row.id) && row.canonical !== 'pending') continue;
      const key = 'wm:voice:' + worker + ':' + row.id;
      try {
        if (sessionStorage.getItem(key) === state) continue;
        sessionStorage.setItem(key, state);
      } catch { /* The in-memory snapshot still works in private browsing. */ }
      const action = requestAction(row, phase ? 'completion' : undefined);
      const message = row.canonical === 'pending' ? ui('New booking request')
        : row.cancelled ? ui('Booking cancelled')
        : phase ? action
        : paid.has(row.id) && row.canonical === 'awaiting_payment' ? ui('Payment successful ✓')
        : [label(row),action].filter(Boolean).join('. ');
      pending.current.set(row.id, message);
    }
    previous.current = next;
    if (!enabled || !pending.current.size) return;
    function announce() {
      if (document.hidden) return pending.current.clear();
      if (isSpeaking()) {
        timer.current = setTimeout(announce, 350);
        return;
      }
      const messages = [...new Set(pending.current.values())].slice(0,3);
      pending.current.clear();
      if (!messages.length) return;
      owns.current = true;
      const text = messages.join('. ');
      speakText(text, lang, error => { owns.current = false; setFailed(error); }, {localText:text});
    }
    clearTimeout(timer.current);
    announce();
  }, [rows, enabled, worker, lang, label, paid, otp]);

  if (Platform.OS !== 'web') return null;
  const hint = ui(enabled ? 'Disable voice alerts' : 'Enable voice alerts');
  return <View style={{position:'absolute',right:14,top:3,zIndex:1}}>
    <Pressable accessibilityRole="switch" accessibilityState={{checked:enabled}}
      accessibilityLabel={hint} accessibilityHint={hint}
      style={{minHeight:44,minWidth:44,alignItems:'center',justifyContent:'center'}}
      onPress={() => {
        reset();
        setFailed(false);
        setEnabled(!enabled);
        if (!enabled) {
          owns.current = true;
          const text = ui('Voice alerts enabled');
          speakText(text, lang, error => { owns.current = false; setFailed(error); }, {localText:text});
        }
      }}>
      <Ionicons name={enabled ? 'volume-high' : 'volume-mute-outline'} size={21} color="#5730a2"/>
    </Pressable>
    {failed && <Text accessibilityRole="alert" onPress={() => setFailed(false)}
      style={{position:'absolute',top:44,right:0,width:230,padding:8,backgroundColor:'#fff',color:'#941b28'}}>
      {ui('Voice unavailable. Check your device voices and retry.')}
    </Text>}
  </View>;
}
