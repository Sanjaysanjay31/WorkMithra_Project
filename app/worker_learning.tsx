import { ui, useUiLanguage, displayLabel, localError } from '@/lib/ui';
import { Ionicons } from '@expo/vector-icons';
import { Stack, useFocusEffect, useRouter } from 'expo-router';
import { useCallback, useRef, useState } from 'react';
import { ActivityIndicator, Image, RefreshControl, ScrollView, StyleSheet, Text, TouchableOpacity, View } from 'react-native';

import Award from '@/components/learning-certificate';
import CoursePlayer from '@/components/course-player';
import { Action, Bar, clock, percent, purple, s } from '@/components/learning-ui';
import SkillMap from '@/components/skill-map';
import { getAuth } from '@/lib/api';
import { Recommendation, Demand, Learning, Lesson, learningApi, loadDemand, message, trades } from '@/lib/learning';

type Page = 'Home' | 'Courses' | 'My Learning' | 'Certificates' | 'Demand' | 'Recommended Skills' | 'Lesson' | 'Award';
type Filter = 'All' | 'Completed' | 'In progress' | 'Quizzes';
type Link = { page: Page; id?: number | string; filter?: Filter };
type Icon = keyof typeof Ionicons.glyphMap;
const links: [Page, Icon][] = [['Home', 'grid-outline'], ['Courses', 'play-circle-outline'],
  ['My Learning', 'book-outline'], ['Certificates', 'ribbon-outline'], ['Demand', 'map-outline']];
function CourseCard({ l, open, history = false }: { l: Lesson; open: () => void; history?: boolean }) {
  const progress = percent(l);
  const pass = [...l.attempts].reverse().find(a => a.score >= 3);
  return <TouchableOpacity accessibilityRole="button" onPress={open} style={s.card}>
    <View style={s.row}>
      <Image style={styles.thumb} source={{ uri: l.thumbnail }} />
      <View style={styles.flex}>
        <Text style={s.label}>{displayLabel(l.profession)} · {displayLabel(l.level)} · {clock(l.duration)}</Text>
        <Text style={s.title}>{l.title}</Text>
      </View>
    </View>
    {!history && <Text style={s.text}>{l.description}</Text>}
    <Bar value={progress} />
    <View style={s.row}>
      <Text style={[s.fine, styles.flex]}>{progress}% · {pass ? 'Completed ' + pass.date.slice(0, 10) : l.watched ? ui("Video watched") : clock(l.seconds) + ' watched'}</Text>
      <Text style={s.label}>{history ? (pass ? ui("Review course") : ui("Continue Learning")) : ui("Watch Video")}  →</Text>
    </View>
    {history && <>
      <Text style={s.label}>{l.watched ? ui("✓ Lesson watched") : ui("Video in progress")} · {l.attempts.length} {ui("attempts")}{!!l.attempts.length && ' · ' + ui('Best') + ' ' + Math.max(...l.attempts.map(a => a.score)) * 20 + '%'}</Text>
      {l.attempts.map((a, i) => <View key={i} style={{ gap: 4 }}>
        <Bar value={a.score * 20} />
        <Text key={i} style={s.fine}>{a.date.slice(0, 10)}   ·   {a.score}/5   ·   {a.score * 20}%   ·   {a.score >= 3 ? ui("Passed") : ui("Try again")}
        {a.revision !== l.revision ? ui(" · Previous version") : ''}</Text></View>)}
    </>}
  </TouchableOpacity>;
}

function Recommendations({ areas, data, go }: { areas: Recommendation[]; data: Learning; go: (l: Link) => void }) {
  return <>{areas.map(a => {
    const courses = data.lessons.filter(l => a.lesson_ids.includes(l.id));
    return <View key={a.skill + a.area} style={s.card}>
      <Text style={styles.demand}>{displayLabel(a.level.toUpperCase())} {ui("DEMAND ·")} {a.count} {ui("requests")}</Text>
      <Text style={s.title}>{displayLabel(a.skill)}</Text>
      <Text style={s.text}>{a.area} · {displayLabel(a.profession)} {ui("· Last 90 days")}</Text>
      <Text style={s.text}>{ui("Local customers need this skill in your trade. It isn’t listed in your profile, services or certificates.")}</Text>
      {courses.map(l => <View key={l.id} style={s.group}>
        <Text style={s.text}>{l.description}</Text>
        <Text style={s.fine}>{l.objectives.join(' · ')}</Text>
        <Text style={s.label}>తెలుగు  ·  {clock(l.duration)}  ·  {l.title}</Text>
        <Action icon="play-circle-outline" label={ui("Explore lesson")} press={() => go({ page: 'Lesson', id: l.id })} />
      </View>)}
      {!courses.length && <Text style={s.fine}>{ui("No matching Telugu lesson published yet.")}</Text>}
    </View>;
  })}</>;
}

export default function WorkerLearning() {
  useUiLanguage();
  const router = useRouter();
  const [trail, setTrail] = useState<Link[]>([{ page: 'Home' }]);
  const current = trail[trail.length - 1];
  const { page, id, filter = 'All' } = current;
  const scroll = useRef<ScrollView>(null);
  const [state, setState] = useState<Learning>();
  const [demand, setDemand] = useState<Demand>();
  const [demandError, setDemandError] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [version, refresh] = useState(0);
  const [trade, setTrade] = useState<string>(trades[0]);
  const top = () => scroll.current?.scrollTo({ y: 0, animated: false });
  function go(next: Link, reset = false) {
    if (page === 'Lesson') { setLoading(true); refresh(v => v + 1); }
    setTrail(reset ? [next] : [...trail, next]);
    top();
  }
  function back() {
    if (page === 'Lesson') { setLoading(true); refresh(v => v + 1); }
    if (trail.length > 1) setTrail(trail.slice(0, -1));
    else if (page !== 'Home') setTrail([{ page: 'Home' }]);
    else if (router.canGoBack()) router.back();
    else router.replace('/worker_profile');
    top();
  }
  useFocusEffect(useCallback(() => {
    let live = true;
    async function load() {
      setLoading(true); setError('');
      try {
        const auth = await getAuth();
        if (!live) return;
        if (!auth?.token || auth.role !== 'worker') { router.replace('/login'); return; }
        setDemand(undefined);
        setDemandError('');
        void loadDemand(90).then(value => { if (live) setDemand(value); })
          .catch(e => { if (live) setDemandError(message(e)); });
        const data = await learningApi<Learning>('/me');
        if (live) setState(data);
      } catch (e) { if (live) setError(message(e)); }
      finally { if (live) setLoading(false); }
    }
    void load();
    return () => { live = false; };
    // Pull-to-refresh also requests a fresh snapshot after leaving a lesson.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [version, router]));

  function content(data: Learning) {
    const { lessons, certificates } = data;
    const done = lessons.filter(l => percent(l) === 100);
    const started = lessons.filter(l => percent(l) < 100 && (l.seconds || l.watched || l.attempts.length));
    const attempts = lessons.flatMap(l => l.attempts);
    const average = attempts.length ? Math.round(attempts.reduce((n, a) => n + a.score * 20, 0) / attempts.length) + '%' : '—';
    const overall = Math.round(lessons.reduce((n, l) => n + percent(l), 0) / (lessons.length || 1));
    const cards = (list: Lesson[], history = false) => list.map(l => <CourseCard key={l.id} l={l} history={history}
      open={() => go({ page: 'Lesson', id: l.id })} />);
    const heading = (title: string, target: Page) => <TouchableOpacity accessibilityRole="button" style={s.row} onPress={() => go({ page: target })}>
      <Text style={[s.heading, styles.flex]}>{displayLabel(title)}</Text><Text style={s.label}>{ui("See all →")}</Text>
    </TouchableOpacity>;
    const explore = <Action icon="play-circle-outline" label={ui("Browse Telugu courses")} press={() => go({ page: 'Courses' }, true)} />;
    const emptyReason = demand?.recommendation_status === 'location'
      ? 'Add your city to your worker profile for local recommendations.'
      : demand?.recommendation_status === 'profession'
        ? 'Add your profession or services to your worker profile to see relevant skills.'
        : demand?.recommendation_status === 'covered'
          ? 'Your skills and certificates already cover the frequent local requests we found.'
          : 'Local demand data is limited. We need 5 requests for a specific skill in your trade from at least 3 customers in your area over 90 days.';
    const suggestions = demandError ? <View style={s.group}>
      <Text style={s.error}>{localError(demandError)}</Text>
      <Action soft icon="refresh" label={ui("Retry recommendations")} press={() => refresh(v => v + 1)} />
    </View> : !demand ? <Text style={s.text}>{ui("Loading local demand...")}</Text>
      : demand.recommendations.length ? <Recommendations areas={demand.recommendations.slice(0, page === 'Home' ? 1 : undefined)} data={data} go={go} />
      : <Text style={s.text}>{displayLabel(emptyReason)}</Text>;

    const lesson = lessons.find(l => l.id === id);
    const award = certificates.find(c => c.id === id);
    const recent = certificates.map(c => lessons.find(l => l.id === c.lesson_id)).filter((l): l is Lesson => !!l);
    const stats: [string, string, Icon, Link][] = [
      [String(done.length), 'Completed', 'checkmark-circle-outline', { page: 'My Learning', filter: 'Completed' }],
      [String(started.length), 'In progress', 'time-outline', { page: 'My Learning', filter: 'In progress' }],
      [String(certificates.length), 'Certificates', 'ribbon-outline', { page: 'Certificates' }],
      [average, 'Quiz average', 'stats-chart-outline', { page: 'My Learning', filter: 'Quizzes' }],
    ];
    switch (page) {
      case 'Home': return <>
        <View style={styles.hero}>
          <Text style={styles.eyebrow}>{ui("MY RECORDS /")} {displayLabel(data.profession.toUpperCase())}</Text>
          <Text style={styles.name}>{ui("Welcome,")} {data.name}</Text>
          <View style={s.row}><Ionicons name="location-outline" color="#efe6ff" size={16} />
            <Text style={styles.light}>{demand?.location || (demandError ? ui("Location unavailable") : ui("My area"))}</Text></View>
          <View style={s.row}><Text style={[styles.light, styles.flex]}>{ui("Overall progress")}</Text><Text style={styles.number}>{overall}%</Text></View>
          <Bar dark value={overall} />
          <Text style={styles.light}>{done.length} {ui("of")} {lessons.length} {ui("courses complete ·")} {attempts.length} {ui("quiz attempts")}</Text>
        </View>
        <View style={s.wrap}>{stats.map(([value, label, icon, link]) =>
          <TouchableOpacity accessibilityRole="button" key={label} style={styles.stat} onPress={() => go(link)}>
            <View style={s.row}>
              <Ionicons name={icon} color={purple} size={22} /><Text style={s.heading}>{value}</Text>
              <View style={styles.flex} /><Ionicons name="chevron-forward" color="#998fb2" size={14} />
            </View>
            <Text style={s.fine}>{displayLabel(label)}</Text>
          </TouchableOpacity>)}</View>
        {!!started.length && <>{heading('Continue learning', 'My Learning')}{cards(started.slice(0, 1))}</>}
        {explore}
        <TouchableOpacity accessibilityRole="button" style={styles.insight} onPress={() => go({ page: 'Demand' })}>
          <View style={s.row}><Ionicons name="location" size={21} color="#096353" />
            <Text style={[s.title, styles.flex]}>{ui("Local demand · 90 days")}</Text>
            <Ionicons name="arrow-forward" size={20} color="#096353" /></View>
          <Text style={s.fine}>{ui("If a booking leaves out the area or skill, we use profile locations or the worker’s main skill.")}</Text>
          <Text style={s.text}>{!demand ? localError(demandError) || ui("Loading local demand…")
            : !demand.location ? ui("Location not set")
              : demand.areas.some(a => a.nearby)
                ? demand.areas.filter(a => a.nearby).reduce((n, a) => n + a.count, 0) + ' ' + ui('job requests ·') + ' ' + demand.location
                : ui('Limited demand data for') + ' ' + demand.location}</Text>
        </TouchableOpacity>
        <View style={s.card}>
          <View style={s.row}>
            <Ionicons name="trending-up" size={24} color={purple} />
            <Text accessibilityRole="header" style={[s.heading, styles.flex]}>{ui("Learn skills in demand near you!")}</Text>
          </View>
          <Text style={s.text}>{ui("Discover which skills customers in your area need most and find courses to improve your chances of getting more work.")}</Text>
          <Action icon="arrow-forward" label={ui("Explore Recommended Skills")} press={() => go({ page: 'Recommended Skills' })} />
        </View>
        {suggestions}
        {!!recent.length && <>{heading('Recently completed', 'Certificates')}{cards(recent.slice(0, 2))}</>}
      </>;
      case 'Recommended Skills': return <>{suggestions}{explore}</>;
      case 'Courses': return <>
        <Text style={s.heading}>{ui("Telugu courses")}</Text>
        <View style={s.wrap}>{[...new Set([...trades, ...lessons.map(l => l.profession)])].map(d =>
          <Action key={d} soft={d !== trade} label={displayLabel(d)} press={() => setTrade(d)} />)}</View>
        {cards(lessons.filter(l => l.profession === trade))}
        {!lessons.some(l => l.profession === trade) && <Text style={s.text}>{ui("Telugu content not yet available for")} {displayLabel(trade)}{ui(". An administrator can publish a course in Course Studio.")}</Text>}
      </>;
      case 'My Learning': {
        const list = filter === 'Quizzes' ? lessons.filter(l => l.attempts.length) : filter === 'Completed'
          ? done : filter === 'In progress' ? started : [...started, ...done];
        return <>
          <Text style={s.heading}>{lessons.filter(l => l.watched).length} {ui("lessons watched")}</Text>
          <Text style={s.text}>{attempts.length} {ui("attempts ·")} {average} {ui("average ·")} {certificates.length} {ui("certificates earned")}</Text>
          <View style={s.card}>
            <Text style={s.title}>{ui("Achievements ·")} {data.coins} {ui("coins")}</Text>
            <Text style={s.text}>{ui("Earn 20 coins for passing and 10 more for a perfect score, once per course.")}</Text>
            {data.rewards.map((r,i) => <View key={i}>
              <Text style={s.label}>+{r.coins} · {displayLabel(r.milestone)}</Text>
              <Text style={s.fine}>{r.title} · {r.date}</Text>
            </View>)}
            <Text style={s.label}>{ui("Overall progress ·")} {overall}%</Text><Bar value={overall} />
            {!!attempts.length && <><Text style={s.label}>{ui("Quiz average ·")} {average}</Text><Bar value={parseInt(average,10)} /></>}
            <Text style={s.text}>{done.length} {ui("completed ·")} {started.length} {ui("in progress")}</Text>
          </View>
          <Text style={s.fine}>{ui("Video progress counts for 80%. Passing the quiz completes the course.")}</Text>
          <View style={s.wrap}>{(['All','Completed','In progress','Quizzes'] as Filter[]).map(f =>
            <Action key={f} label={ui(f)} soft={filter !== f} press={() => setTrail([...trail.slice(0,-1), { page, filter: f }])} />)}</View>
          {cards(list, true)}
          {!list.length && <><Text style={s.text}>{ui("No activity in this view yet.")}</Text>{explore}</>}
        </>;
      }
      case 'Lesson': return lesson ? <CoursePlayer lesson={lesson} top={top}
        history={() => go({ page: 'My Learning' }, true)}
        certificate={cid => go({ page: 'Award', id: cid })} /> : <Text>{ui("Course no longer published.")}</Text>;
      case 'Certificates': return <>
        <Text style={s.heading}>{ui("My certificates ·")} {certificates.length}</Text>
        {certificates.map(c => <TouchableOpacity accessibilityRole="button" key={c.id} style={s.card} onPress={() => go({ page: 'Award', id: c.id })}>
          <Ionicons name="ribbon" size={32} color="#a66c17" />
          <Text style={s.title}>{c.title}</Text>
          <Text style={s.text}>{c.name} · {c.date} · {c.score * 20}%</Text>
          <Text style={s.label}>{ui("View & download →")}</Text>
        </TouchableOpacity>)}
        {!certificates.length && <><Text style={s.text}>{ui("Pass a course quiz with 60% to earn your first certificate.")}</Text>{explore}</>}
      </>;
      case 'Award': return award && <><Award certificate={award} /><Action label={ui("My Learning")} press={() => go({ page: 'My Learning' }, true)} /></>;
      case 'Demand': return <SkillMap home={demand?.location} open={lid => go({ page: 'Lesson', id: lid })} />;
    }
  }
  if (!state && loading) {
    return <View style={[s.page, { justifyContent: 'center' }]}><ActivityIndicator color={purple} /></View>;
  }
  return <View style={s.page}>
    <Stack.Screen options={{ headerShown: false }} />
    <View style={styles.header}>
      <TouchableOpacity accessibilityRole="button" onPress={back} accessibilityLabel={ui("Back")} hitSlop={10}><Ionicons name="arrow-back" color={purple} size={24} /></TouchableOpacity>
      <Text style={[s.heading, styles.flex]}>{page === 'Home' ? ui("Skill Development") : ui(page)}</Text>
      <TouchableOpacity accessibilityRole="button" onPress={() => go({ page: 'Home' }, true)} accessibilityLabel={ui("Dashboard")} hitSlop={10}>
        <Ionicons name="school" color={purple} size={24} />
      </TouchableOpacity>
    </View>
    <ScrollView ref={scroll} contentContainerStyle={styles.body} refreshControl={page === 'Lesson' ? undefined :
      <RefreshControl refreshing={loading} onRefresh={() => refresh(v => v + 1)} />}>
      {loading ? <ActivityIndicator size="large" color={purple} /> : error ? <>
        <Text style={s.error}>{localError(error)}</Text><Action label={ui("Retry")} press={() => refresh(v => v + 1)} />
      </> : state && content(state)}
    </ScrollView>
    <View style={styles.nav}>{links.map(([p, icon]) => <TouchableOpacity accessibilityRole="button" key={p} style={styles.navItem}
      onPress={() => go({ page: p }, true)}>
      <Ionicons name={icon} size={21} color={p === page ? purple : '#777185'} />
      <Text style={{ color: p === page ? purple : '#655f75', textAlign: 'center', fontSize: 10, fontWeight: '700' }}>{ui(p)}</Text>
    </TouchableOpacity>)}</View>
  </View>;
}

const styles = StyleSheet.create({
  flex: { flex: 1 },
  header: { flexDirection: 'row', alignItems: 'center', padding: 16, gap: 14, backgroundColor: 'white' },
  body: { width: '100%', alignSelf: 'center', maxWidth: 760, padding: 15, gap: 16, paddingBottom: 90 },
  hero: { backgroundColor: '#57329e', borderRadius: 22, padding: 20, gap: 9 },
  eyebrow: { fontWeight: '800', fontSize: 11, letterSpacing: 1.6, color: '#e4d8ff' },
  name: { color: 'white', fontSize: 25, fontWeight: '800', letterSpacing: -0.7 },
  number: { color: '#ddffc9', fontSize: 24, fontWeight: '800' },
  light: { color: '#f0ebff', fontSize: 13 },
  stat: { flexGrow: 1, flexBasis: '46%', backgroundColor: 'white', borderRadius: 15, padding: 13, gap: 4 },
  thumb: { width: '32%', aspectRatio: 1.45, borderRadius: 12, backgroundColor: '#ede6fc' },
  insight: { backgroundColor: '#e0f5ed', padding: 16, borderRadius: 16, gap: 8 },
  demand: { color: '#126e5b', fontWeight: '800', fontSize: 12 },
  nav: { flexDirection: 'row', backgroundColor: 'white', borderTopColor: '#ebe7f3', borderTopWidth: 1 },
  navItem: { flex: 1, gap: 4, alignItems: 'center', paddingVertical: 12 },
});
