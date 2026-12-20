import { ui, localError, useUiLanguage } from '@/lib/ui';
import { ResizeMode, Video } from 'expo-av';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Linking, Platform, Text, TouchableOpacity, View } from 'react-native';
import { WebView } from 'react-native-webview';
import { BASE_URL } from '@/lib/api';
import { Lesson, Result, learningApi } from '@/lib/learning';
import { Language, languages, quizText } from '@/lib/quiz-text';
import { Action, Bar, clock, s } from './learning-ui';

type Tick = { seconds: number; watched: boolean };

function YouTube({ lesson, tick }: { lesson: Lesson; tick: (p: Tick) => void }) {
  const frame = useRef<HTMLIFrameElement>(null);
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  const receive = useCallback((payload: string) => {
    try {
      const p = JSON.parse(payload);
      if (p.error) setFailed(true);
      if (p.ready) setFailed(false);
      if (Number.isInteger(p.seconds) && p.seconds >= 0 && typeof p.watched === 'boolean') tick(p);
    } catch { /* Ignore other iframe traffic. */ }
  }, [tick]);
  useEffect(() => {
    if (Platform.OS !== 'web') return;
    function listen(e: MessageEvent) {
      if (e.source === frame.current?.contentWindow && typeof e.data === 'string') receive(e.data);
    }
    window.addEventListener('message', listen);
    return () => window.removeEventListener('message', listen);
  }, [receive]);
  const html = useMemo(() => `<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
    <style>body{margin:0;background:#161124;color:white}iframe{width:100vw;height:100vh;border:0}</style>
    <div id="player">Loading YouTube…</div><script>
    const send = obj => window.ReactNativeWebView ? window.ReactNativeWebView.postMessage(JSON.stringify(obj))
      : parent.postMessage(JSON.stringify(obj),'*');
    let stall=setTimeout(()=>send({error:true}),15000);
    function onYouTubeIframeAPIReady(){
      const player=new YT.Player('player',{videoId:'${lesson.youtube}',playerVars:{
        playsinline:1,start:${lesson.watched ? 0 : lesson.seconds},rel:0},
        events:{onReady:()=>{clearTimeout(stall);send({ready:true})},
          onError:()=>send({error:true}),onStateChange:e=>{
          clearTimeout(stall);
          if(e.data===3)stall=setTimeout(()=>send({error:true}),12000);
          if(e.data===1)send({ready:true});
          clearInterval(window.timer);
          const update=()=>send({seconds:Math.floor(player.getCurrentTime()),watched:e.data===0});
          if(e.data===1)window.timer=setInterval(update,2000);
          if(e.data===0||e.data===2)update();
        }}});
    }</script><script src="https://www.youtube.com/iframe_api" onerror="send({error:true})"></script>`, [lesson]);
  return <>
    <View key={retry} style={{ height: 220, overflow: 'hidden', borderRadius: 14, backgroundColor: '#161124' }}>
      {Platform.OS === 'web' ? <iframe ref={frame} title={lesson.title} srcDoc={html}
        allow="fullscreen; encrypted-media; picture-in-picture" allowFullScreen
        style={{ border: 0, width: '100%', height: '100%' }} /> :
        <WebView originWhitelist={['*']} source={{ html, baseUrl: BASE_URL + '/' }}
          allowsInlineMediaPlayback allowsFullscreenVideo onError={() => setFailed(true)}
          onMessage={e => receive(e.nativeEvent.data)} />}
    </View>
    {failed && <>
      <Text style={s.error}>{ui("Playback is taking too long or unavailable. Retry or watch directly on YouTube.")}</Text>
      <Action soft label={ui("Retry player")} press={() => { setFailed(false); setRetry(retry + 1); }} />
    </>}
    <Text style={s.fine}>{ui("For captions, look for CC on YouTube. If available, use Settings → Subtitles/CC → Auto-translate and select your language.")}</Text>
    <Action soft icon="open-outline" label={ui("Open on YouTube")} press={() => {
      Linking.openURL('https://www.youtube.com/watch?v=' + lesson.youtube).catch(() => setFailed(true));
    }} />
  </>;
}

export default function CoursePlayer({ lesson: l, certificate, history, top }: {
  lesson: Lesson; certificate: (id: string) => void; history: () => void; top: () => void;
}) {
  const {lang: appLang} = useUiLanguage();
  const initial = appLang === 'te' || appLang === 'hi' ? appLang : 'en';
  const [lang, setLang] = useState<Language>(initial);
  useEffect(() => setLang(initial), [initial]);
  const copy = quizText[lang];
  const translated = l.questions.every(item => item.translations?.te && item.translations?.hi);
  const questions = l.questions.map(item => lang === 'en' ? item : item.translations?.[lang] ?? item);
  const [step, setStep] = useState(-1);
  const [answers, setAnswers] = useState<number[]>([]);
  const [result, setResult] = useState<Result>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [watched, setWatched] = useState(l.watched);
  const [retry, setRetry] = useState(0);
  const last = useRef(l.seconds);
  const [resume] = useState(l.watched ? 0 : l.seconds);
  const base = '/lessons/' + l.id;
  const tick = useCallback(async ({ seconds, watched: done }: Tick) => {
    if (!done && (seconds <= last.current || (last.current && seconds - last.current < 8))) return;
    const prior = last.current;
    last.current = seconds;
    try {
      const p = await learningApi<Tick>(base + '/progress', 'PUT',
        { revision: l.revision, seconds, watched: done });
      if (p.watched) setWatched(true);
      setError('');
    } catch { last.current = prior; setError('Playback progress could not be saved. Reconnect and try again.'); }
  }, [base, l.revision]);
  function go(n: number) { setStep(n); setError(''); top(); }
  async function submit() {
    setBusy(true);
    try {
      setResult(await learningApi<Result>(base + '/attempts', 'POST', { revision: l.revision, answers }));
      go(6);
    } catch { setError('submit'); }
    finally { setBusy(false); }
  }
  const q = questions[step];
  return <>
    <Text style={s.label}>{l.domain.toUpperCase()}   /   తెలుగు   ·   {clock(l.duration)}</Text>
    <Text style={s.heading}>{l.title}</Text>
    {translated ? <View style={s.group}>
      <Text style={s.label}>{copy.language}</Text>
      <View style={s.wrap}>{(Object.keys(languages) as Language[]).map(code =>
        <Action key={code} label={languages[code]} soft={lang !== code} press={() => setLang(code)} />)}</View>
    </View> : <Text style={s.fine}>{ui("This older quiz needs translations in Course Studio. English remains available.")}</Text>}
    {!!error && <Text style={s.error}>{error === 'submit' ? copy.error : localError(error)}</Text>}
    {step < 0 ? <>
      {l.youtube ? <YouTube lesson={l} tick={tick} /> : <View style={s.group}>
        <Video key={retry} source={{ uri: l.video_url }} useNativeControls resizeMode={ResizeMode.CONTAIN}
          style={{ width: '100%', aspectRatio: 16 / 9, backgroundColor: '#161124' }}
          positionMillis={resume * 1000}
          onError={() => setError('Video unavailable. Check the link or your connection.')}
          onPlaybackStatusUpdate={p => { if (p.isLoaded) void tick({ seconds: Math.floor(p.positionMillis / 1000), watched: p.didJustFinish }); }} />
        {!!error && <Action soft label={ui("Reload video")} press={() => { setError(''); setRetry(retry + 1); }} />}
      </View>}
      <Text style={s.text}>{l.description}</Text>
      {l.domain.toLowerCase().includes('electri') && <Text style={s.demo}>{ui("For observation only. Never copy live tests. A qualified electrician must isolate and verify the circuit before work.")}</Text>}
      <View style={s.card}>
        <Text style={s.title}>{ui("What you’ll learn")}</Text>
        {l.objectives.map((o, i) => <Text key={i} style={s.text}>{i + 1}.  {o}</Text>)}
        <Text style={s.fine}>{watched ? ui("✓ Lesson watched") : ui("Watch here for automatic progress. External playback does not sync.")}</Text>
        {!watched && <Action soft label={ui("Mark lesson watched")} press={() => tick({ seconds: l.duration, watched: true })} />}
      </View>
      <Text style={s.text}>{copy.instructions}</Text>
      <Action soft label={copy.history} press={history} />
      <Action label={l.attempts.length ? copy.retake : copy.start} press={() => go(0)} icon="school-outline" />
    </> : result ? <>
      <View style={s.card}>
        <Text style={s.heading}>{result.passed ? copy.pass : copy.fail} · {result.score}/5 · {result.percentage}%</Text>
        {result.certificate_id && <Action label={copy.certificate} icon="ribbon-outline" press={() => certificate(result.certificate_id!)} />}
        <Action soft label={copy.history} press={history} />
        <Action soft label={copy.retake} press={() => { setAnswers([]); setResult(undefined); go(0); }} />
      </View>
      <Text style={s.heading}>{copy.review}</Text>
      {questions.map((item, i) => <View key={i} style={s.card}>
        <Text style={s.title}>{i + 1}. {item.prompt}</Text>
        {answers[i] !== result.correct[i] && <Text style={s.error}>{copy.yours} · {item.options[answers[i]]}</Text>}
        <Text style={{ color: '#13634e' }}>✓ {copy.right} · {item.options[result.correct[i]]}</Text>
        {!!result.explanations?.[i]?.[lang] && <Text style={s.text}>{result.explanations[i][lang]}</Text>}
      </View>)}
    </> : q ? <View style={s.card}>
      <Text style={s.label}>{copy.question(step + 1)}</Text>
      <Text style={s.fine}>{copy.choose}</Text>
      <Bar value={(step + 1) * 20} />
      <Text style={s.title}>{q.prompt}</Text>
      {q.options.map((option, i) => <TouchableOpacity key={i} accessibilityRole="radio"
        accessibilityState={{ checked: answers[step] === i }}
        onPress={() => { const next = [...answers]; next[step] = i; setAnswers(next); }}
        style={[s.card, answers[step] === i && { borderColor: '#6739b6', backgroundColor: '#efe9ff' }]}>
        <Text style={s.text}>{'ABCD'[i]}   {option}</Text>
      </TouchableOpacity>)}
      <Action label={step === 4 ? copy.check : copy.next} disabled={answers[step] == null} press={() => go(step + 1)} />
      <Action soft label={step ? copy.previous : copy.lesson} press={() => go(step - 1)} />
    </View> : <>
      <Text style={s.title}>{copy.confirm}</Text>
      {questions.map((item, i) => <TouchableOpacity key={i} style={s.card} disabled={busy} onPress={() => go(i)}>
        <Text style={s.title}>{i + 1}. {item.prompt}</Text>
        <Text style={s.label}>{item.options[answers[i]]} · {copy.edit}</Text>
      </TouchableOpacity>)}
      <Action label={busy ? copy.busy : copy.submit} disabled={busy} press={submit} />
    </>}
  </>;
}
