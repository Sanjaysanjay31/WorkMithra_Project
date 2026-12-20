import { ui, displayLabel, localError } from '@/lib/ui';
import { useEffect, useState } from 'react';
import { ActivityIndicator, ScrollView, Text, TextInput, TouchableOpacity, View } from 'react-native';
import { Demand, loadDemand, message, trades } from '@/lib/learning';
import DemandHeatmap from './DemandHeatmap';
import { Action, s } from './learning-ui';

function Filters({ items, value, choose }: { items: readonly string[]; value: string; choose: (v: string) => void }) {
  return <ScrollView horizontal contentContainerStyle={{ gap: 6 }}>
    {items.map(item => <Action key={item} soft={value !== item} label={displayLabel(item)} press={() => choose(item)} />)}
  </ScrollView>;
}

export default function SkillMap({ home, open }: { home?: string; open: (id: number) => void }) {
  const [data, setData] = useState<Demand>();
  const [city, setCity] = useState(home && ['Kakinada','Rajahmundry','Visakhapatnam','Vijayawada','Guntur'].includes(home) ? home : 'Kakinada');
  const [search, setSearch] = useState('');
  const [area, setArea] = useState('');
  const [mode, setMode] = useState<'auto' | 'live' | 'demo'>('auto');
  const sample = data?.demo ?? mode === 'demo';
  const [days, setDays] = useState(90);
  const [trade, setTrade] = useState<string>(trades[0]);
  const [skill, setSkill] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(true);
  const [version, refresh] = useState(0);
  useEffect(() => {
    let live = true;
    setBusy(true); setError(''); setData(undefined);
    const filters = { city, area, trade, skill };
    loadDemand(days, mode === 'demo', filters).then(next => {
      if (live && mode === 'auto' && !area && !skill && !next.areas.length) {
        return loadDemand(days, true, filters);
      }
      return next;
    }).then(next => {
      if (live) setData(next);
    }).catch(e => { if (live) setError(message(e)); }).finally(() => { if (live) setBusy(false); });
    return () => { live = false; };
  }, [days, mode, city, area, trade, skill, version]);

  const place = data?.locations.find(l => l.city === city);
  const term = search.trim().toLowerCase();
  const matches = data?.locations.flatMap(p => [p.city, ...Object.keys(p.zones)]
    .filter(name => name.toLowerCase().includes(term) && (term || name === p.city))
    .map(name => ({ name, city: p.city }))) ?? [];
  const stats = data?.summary;
  const relevant = [...new Set(data?.areas.flatMap(a => a.lesson_ids) ?? [])];
  function selectArea(name: string) {
    if (sample) setMode('demo');
    setArea(name);
  }
  const toggle = (name: string) => selectArea(area === name ? '' : name);
  return <>
    <Text style={s.heading}>{ui("Skill demand heatmap")}</Text>
    <View style={s.card}>
      <Text style={s.label}>{ui("LOCATION ·")} {city}{area ? ' / ' + area : ''}</Text>
      <TextInput accessibilityLabel={ui("Search city or area")} value={search} onChangeText={setSearch}
        style={{ backgroundColor: '#f2eff8', padding: 12, borderRadius: 10, color: '#241941' }}
        placeholderTextColor="#625578" placeholder={ui("Search city or area")} />
      <View style={s.wrap}>
        {matches.map(m => <Action key={m.city + m.name} label={m.name}
          soft={city !== m.city || m.name !== (area || city)} press={() => {
            setCity(m.city); setArea(m.city === m.name ? '' : m.name); setSearch(''); setSkill('');
          }} />)}
        {!!term && !matches.length && <Text style={s.text}>{ui("No matching location.")}</Text>}
      </View>
      {place && <Filters items={['All areas', ...Object.keys(place.zones)]} value={area || ui("All areas")}
        choose={name => selectArea(name === 'All areas' ? '' : name)} />}
    </View>
    <Text style={s.label}>{ui("PROFESSION")}</Text>
    <View style={s.wrap}>{trades.map(t => <Action key={t} label={displayLabel(t)} soft={t !== trade}
      press={() => { setTrade(t); setSkill(''); }} />)}</View>
    <Filters items={['7 days','30 days','90 days']} value={days + ' days'}
      choose={d => { setDays(parseInt(d,10)); setSkill(''); }} />
    {!busy && !error && data && data.skills.length > 0 && <Filters items={['All skills', ...data.skills]}
      value={skill || 'All skills'} choose={v => { if (sample) setMode('demo'); setSkill(v === 'All skills' ? '' : v); }} />}
    {busy ? null : sample ? <Text style={s.demo}>{ui("DEMO DATA ·")} {mode === 'auto' ? ui("No reportable live groups. ") : ''} {ui("Simulated requests and bookings. No customer records or real prices.")}</Text>
      : <Text style={s.fine}>{ui("Live · Each group needs three customers. Accepted bookings are part of total requests. Areas use nearby landmarks or city-wide estimates.")}</Text>}
    {(sample || (!busy && !error && !data?.areas.length)) && <Action soft
      label={sample ? ui("Return to live demand") : ui("Explore separate demo map")}
      press={() => { setBusy(true); setSkill(''); setMode(sample ? 'live' : 'demo'); }} />}
    {busy ? <ActivityIndicator accessibilityLabel={ui("Loading demand")} /> : error ? <>
      <Text style={s.error}>{localError(error)}</Text><Action label={ui("Retry")} press={() => refresh(v => v + 1)} />
    </> : data && place && stats && <>
      <View style={s.card}>
        <Text style={s.title}>{displayLabel(trade)} · {area || city}</Text>
        <Text style={s.heading}>{stats.requests} {ui("requests ·")} {stats.bookings} {ui("bookings")}</Text>
        {!!area && !!stats.levels[area] && <Text style={s.text}>{ui("Demand level ·")} {displayLabel(stats.levels[area])}</Text>}
        {stats.top_area && <Text style={s.text}>{ui("Highest demand ·")} {stats.top_area}</Text>}
        {stats.top_skill && <Text style={s.text}>{ui("Most requested ·")} {displayLabel(stats.top_skill)}</Text>}
        {stats.average_price != null && <Text style={s.text}>{ui("Average final price · ₹")}{stats.average_price.toFixed(2)}</Text>}
        {!data.areas.length && <Text style={s.text}>{ui("No reportable demand for this selection. Try another area or a longer period.")}</Text>}
      </View>
      <DemandHeatmap center={place.zones[area] ?? place.center} areas={data.areas} selected={area} onSelect={selectArea} />
      <View style={s.wrap}>{[
        ['Low', '#178843'],
        ['Moderate', '#b58900'],
        ['High', '#d96b08'],
        ['Very High', '#c72030'],
      ].map(([name, color]) =>
        <Text key={name} style={{ color, fontWeight: '700' }}>
          ● {displayLabel(name)} · {Object.values(stats.levels).filter(v => v === name).length}
        </Text>)}</View>
      <Text style={s.fine}>{ui("Area totals · Low 1–4 · Moderate 5–9 · High 10–14 · Very High 15+. Tap a marker or an area to focus.")}</Text>
      {Object.entries(stats.levels).map(([zone, level]) => <TouchableOpacity key={zone} style={s.card} onPress={() => toggle(zone)}>
        <Text style={s.title}>{zone} · {displayLabel(level)} {area === zone ? '−' : '+'}</Text>
        {data.areas.filter(a => a.area === zone).map(a => <Text key={displayLabel(a.skill)} style={s.text}>
          {displayLabel(a.profession)} · {displayLabel(a.skill)} · {a.count} {ui("requests ·")} {a.bookings} {ui("bookings ·")} {a.level}
        </Text>)}
      </TouchableOpacity>)}
      {!!relevant.length && !sample && <View style={s.card}>
        <Text style={s.title}>{ui("Related Telugu lessons")}</Text>
        <Text style={s.text}>{ui("Based on")} {trade.toLowerCase()} {ui("requests in")} {area || city}</Text>
        {relevant.map(id => <Action key={id} soft label={data.courses[id]} press={() => open(id)} />)}
      </View>}
    </>}
  </>;
}
