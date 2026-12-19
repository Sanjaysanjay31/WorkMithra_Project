import { Ionicons } from '@expo/vector-icons';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Lesson } from '@/lib/learning';

export const purple = '#6739b6';
export function percent(l: Lesson) {
  if (l.attempts.some(a => a.score >= 3)) return 100;
  return l.watched ? 80 : Math.min(79, Math.round(l.seconds / l.duration * 80));
}
export function clock(seconds: number) {
  return Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0');
}
export function Bar({ value, dark }: { value: number; dark?: boolean }) {
  return <View accessibilityRole="progressbar" accessibilityValue={{ now: value, min: 0, max: 100 }}
    style={{ height: 7, borderRadius: 8, overflow: 'hidden', backgroundColor: dark ? '#9068d0' : '#ece8f5' }}>
    <View style={{ width: `${value}%`, height: 7, backgroundColor: dark ? '#d7ffba' : value === 100 ? '#13846c' : purple }} />
  </View>;
}
export function Action({ label, press, soft, disabled, icon }: {
  label: string; press: () => void; soft?: boolean; disabled?: boolean; icon?: keyof typeof Ionicons.glyphMap;
}) {
  const color = soft ? purple : 'white';
  return <TouchableOpacity accessibilityRole="button" disabled={disabled} onPress={press}
    style={[s.button, soft && { backgroundColor: '#f1ebff' }, disabled && { opacity: 0.55 }]}>
    {icon && <Ionicons name={icon} color={color} size={18} />}
    <Text style={{ fontWeight: '700', color, flexShrink: 1, textAlign: 'center' }}>{label}</Text>
  </TouchableOpacity>;
}
export const s = StyleSheet.create({
  page: { flex: 1, backgroundColor: '#f6f5fa' },
  row: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  wrap: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  group: { gap: 12 },
  card: { backgroundColor: 'white', borderRadius: 18, padding: 15, gap: 11, borderWidth: 1, borderColor: '#ebe7f3' },
  heading: { color: '#241941', fontWeight: '800', fontSize: 20, letterSpacing: -0.4 },
  title: { color: '#241941', fontWeight: '700', fontSize: 16, lineHeight: 22 },
  label: { fontSize: 12, color: purple, fontWeight: '800', letterSpacing: 0.35 },
  text: { color: '#524d66', fontSize: 14, lineHeight: 21 },
  fine: { color: '#68617e', fontSize: 12, lineHeight: 18 },
  error: { color: '#a32a40', lineHeight: 20 },
  button: { backgroundColor: purple, paddingHorizontal: 14, paddingVertical: 13, borderRadius: 13,
    flexDirection: 'row', justifyContent: 'center', alignItems: 'center', gap: 8 },
  demo: { color: '#7b4c0e', fontWeight: '700', backgroundColor: '#fff0cb', padding: 10, borderRadius: 10, fontSize: 12, lineHeight: 17 },
});
