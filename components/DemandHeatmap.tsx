import { displayLabel, ui, useUiLanguage } from '@/lib/ui';
import { useEffect, useMemo, useRef } from 'react';
import { Platform, Text, View } from 'react-native';
import { WebView } from 'react-native-webview';
import { Area, Point } from '@/lib/learning';
import { s } from './learning-ui';

type Props = { center: Point; areas: Area[]; selected: string; onSelect: (area: string) => void };

export default function DemandHeatmap({ center, areas, selected, onSelect }: Props) {
  const {lang} = useUiLanguage();
  const cartoApiKey = (process.env.EXPO_PUBLIC_CARTO_API_KEY || '').trim();
  const frame = useRef<HTMLIFrameElement>(null);
  useEffect(() => {
    if (Platform.OS !== 'web') return;
    const receive = (event: MessageEvent) => {
      if (event.source === frame.current?.contentWindow && areas.some(a => a.area === event.data?.zone)) {
        onSelect(event.data.zone);
      }
    };
    window.addEventListener('message', receive);
    return () => window.removeEventListener('message', receive);
  }, [areas, onSelect]);

  const html = useMemo(() => {
    if (!cartoApiKey) return '';
    const groups = [...new Set(areas.map(a => a.area))].map(name => {
      const rows = areas.filter(a => a.area === name);
      const count = rows.reduce((n, a) => n + a.count, 0);
      const bookings = rows.reduce((n, a) => n + a.bookings, 0);
      const level = count >= 15 ? 'Very High' : count >= 10 ? 'High' : count >= 5 ? 'Moderate' : 'Low';
      const topRow = [...rows].sort((a, b) => b.count - a.count)[0];
      const priced = rows.filter(a => a.average_price != null);
      const avgPrice = priced.length ? (priced.reduce((s, a) => s + (a.average_price || 0), 0) / priced.length).toFixed(2) : null;
      const details = [
        `${displayLabel(topRow.profession)} · ${ui('Top skill')}: ${displayLabel(topRow.skill)}`,
        `${count} ${ui('requests')} · ${bookings} ${ui('bookings')} · ${displayLabel(level)}`,
        ...(avgPrice ? [ui('Avg price: ₹{amount}', {amount:avgPrice})] : []),
      ];
      return { name, center: rows[0].center, count, level, details };
    }).filter(g => g.center);
    const tileUrl = `https://basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}.png?key=${encodeURIComponent(cartoApiKey)}`;
    // Only public landmarks and aggregate text are passed to the isolated map.
    const payload = JSON.stringify({ groups, center, selected, tileUrl }).replace(/</g, '\\u003c');
    return `<!doctype html><html lang="${lang}"><head><meta name="viewport" content="width=device-width,initial-scale=1">
    <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"
      integrity="sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY=" crossorigin="">
    <style>body{margin:0;font:14px system-ui;background:#eef2f5}#map{height:100vh}
      .leaflet-popup-content{white-space:pre-line;line-height:1.6}</style></head>
    <body><div id="map">Loading map…</div>
    <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"
      integrity="sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=" crossorigin=""></script>
    <script src="https://unpkg.com/leaflet.heat@0.2.0/dist/leaflet-heat.js"
      integrity="sha256-65UqrlgGoRAnKfKRuriH3eeDrOhZgZo1SCenduc+SGo=" crossorigin=""></script>
    <script>
    const {groups,center,selected,tileUrl}=${payload};
    const box=document.getElementById('map');
    box.textContent='Map unavailable. See the area details below.';
    if(window.L){
      box.textContent='';
      const map=L.map('map',{minZoom:5,maxZoom:18}).setView(center,selected?14:12);
      const tiles=L.tileLayer(tileUrl,{
        attribution:'&copy; OpenStreetMap contributors &copy; CARTO',
        maxZoom:20
      }).addTo(map);
      let tileErrors=0;
      tiles.on('tileerror',()=>{tileErrors++;if(tileErrors>=1&&!document.getElementById('tile-warn')){const w=document.createElement('div');w.id='tile-warn';w.style.cssText='position:absolute;top:8px;left:50%;transform:translateX(-50%);z-index:999;background:rgba(255,255,255,.94);padding:6px 12px;border-radius:8px;font-size:12px;color:#b82133;text-align:center;max-width:90%';w.textContent='Map tiles failed to load. Check EXPO_PUBLIC_CARTO_API_KEY and your internet connection.';document.body.appendChild(w);}});
      setTimeout(()=>map.invalidateSize(),120);
      if(!selected && groups.length)map.fitBounds([center,...groups.map(g=>g.center)],{padding:[38,38],maxZoom:13});
      if(L.heatLayer && groups.length)L.heatLayer(groups.map(g=>[...g.center,Math.min(1,g.count/16)]),{
        radius:40,blur:24,maxZoom:10,minOpacity:.3,
        gradient:{0.2:'#11ae53',0.42:'#fada13',0.7:'#ff8516',1:'#dd192d'}
      }).addTo(map);
      for(const g of groups){
        const info=document.createElement('div');
        info.textContent=[g.name,...g.details].join('\\n');
        const marker=L.circleMarker(g.center,{radius:11,color:'#fff',weight:2,fillOpacity:1,
          fillColor:g.count>=15?'#c72030':g.count>=10?'#f27c13':g.count>=5?'#f0c40c':'#178843'})
          .addTo(map).bindPopup(info,{maxWidth:240});
        marker.on('click',()=>{
          const event={zone:g.name};
          if(window.ReactNativeWebView)window.ReactNativeWebView.postMessage(JSON.stringify(event));
          else parent.postMessage(event,'*');
        });
        if(selected===g.name)marker.openPopup();
      }
      if(!groups.length)L.marker(center).addTo(map).bindPopup('Selected location · No reportable demand');
    }</script></body></html>`;
  }, [areas, cartoApiKey, center, selected, lang]);
  if (!cartoApiKey) {
    return <View style={{ gap: 6 }}>
      <View style={[s.card, { borderColor: '#c72030', borderWidth: 1 }]}>
        <Text style={s.error}>{ui("Map unavailable: CARTO API key is missing.")}</Text>
        <Text style={s.text}>{ui("Add EXPO_PUBLIC_CARTO_API_KEY to the root .env file and restart Expo to load geographical map tiles.")}</Text>
      </View>
      <Text style={s.fine}>{ui("© OpenStreetMap contributors © CARTO · Markers represent public reference points, not household locations.")}</Text>
    </View>;
  }
  return <View style={{ gap: 6 }}>
    {Platform.OS === 'web' ? <iframe ref={frame} title={ui("Skill demand heatmap")} sandbox="allow-scripts" srcDoc={html}
      style={{ border: 0, width: '100%', height: 340, borderRadius: 14 }} /> :
      <View style={{ height: 340, borderRadius: 14, overflow: 'hidden' }}>
        <WebView source={{ html }} originWhitelist={['*']} applicationNameForUserAgent="WorkMithra"
          onShouldStartLoadWithRequest={r => r.url === 'about:blank' || r.url.startsWith('data:text/html')}
          onMessage={e => {
            try {
              const { zone } = JSON.parse(e.nativeEvent.data);
              if (areas.some(a => a.area === zone)) onSelect(zone);
            } catch { /* Ignore unrelated messages. */ }
          }} />
      </View>}
    <Text style={s.fine}>{ui("© OpenStreetMap contributors © CARTO · Markers represent public reference points, not household locations.")}</Text>
  </View>;
}
