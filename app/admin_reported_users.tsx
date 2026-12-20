import { ui, useUiLanguage, displayLabel, localError } from '@/lib/ui';
import Avatar from '@/components/avatar';
import { AdminBottomNav, AdminScreenHeader } from '@/components/admin-portal-header';
import { authFetch, expectJson } from '@/lib/api';
import { Ionicons } from '@expo/vector-icons';
import { Stack, useRouter } from 'expo-router';
import React, { useCallback, useEffect, useState } from 'react';
import {
  ActivityIndicator,
  FlatList,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';

type ReportedUserItem = {
  id: number;
  display_id: string;
  role: 'user' | 'worker';
  role_label: string;
  full_name: string;
  profile_image?: string | null;
  report_count: number;
  open_count: number;
  latest_report_at: string | null;
  account_status: string;
  risk_indicator: string;
};

export default function AdminReportedUsersScreen() {
  useUiLanguage();
  const router = useRouter();
  const [roleFilter, setRoleFilter] = useState<'all' | 'user' | 'worker'>('all');
  const [items, setItems] = useState<ReportedUserItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const loadReported = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const data = await expectJson<{ items: ReportedUserItem[] }>(
        await authFetch(`/admin/reported-users?role=${roleFilter}`),
        'Could not load reported users',
      );
      setItems(data.items || []);
    } catch (e: any) {
      setError(e?.message || 'Could not load reported users');
    } finally {
      setLoading(false);
    }
  }, [roleFilter]);

  useEffect(() => { void loadReported(); }, [loadReported]);

  return (
    <View style={styles.screen}>
      <Stack.Screen options={{ headerShown: false }} />
      <AdminScreenHeader
        title={ui("Reported Users")}
        subtitle={ui("Users who have received complaints or multiple reports")}
      />

      <View style={styles.filterBar}>
        {(['all', 'user', 'worker'] as const).map((r) => {
          const active = roleFilter === r;
          const label = r === 'all' ? 'All Roles' : r === 'user' ? 'Customers' : 'Workers';
          return (
            <TouchableOpacity accessibilityRole="button"
              key={r}
              style={[styles.pill, active && styles.pillActive]}
              onPress={() => setRoleFilter(r)}
            >
              <Text style={[styles.pillText, active && styles.pillTextActive]}>{displayLabel(label)}</Text>
            </TouchableOpacity>
          );
        })}
      </View>

      <View style={{ flex: 1 }}>
      {loading ? (
        <ActivityIndicator size="large" color="#6F42C1" style={{ marginTop: 32 }} />
      ) : error ? (
        <View style={styles.centerBox}>
          <Text style={styles.errText}>{localError(error)}</Text>
          <TouchableOpacity accessibilityRole="button" style={styles.retryBtn} onPress={() => void loadReported()}>
            <Text style={styles.retryText}>{ui("Retry")}</Text>
          </TouchableOpacity>
        </View>
      ) : items.length === 0 ? (
        <View style={styles.centerBox}>
          <Ionicons name="shield-checkmark-outline" size={36} color="#10b981" />
          <Text style={styles.emptyText}>{ui("No reported users right now")}</Text>
        </View>
      ) : (
        <FlatList
          data={items}
          keyExtractor={(item) => `${item.role}-${item.id}`}
          contentContainerStyle={{ padding: 16, paddingBottom: 80 }}
          renderItem={({ item }) => (
            <TouchableOpacity accessibilityRole="button"
              style={styles.card}
              activeOpacity={0.85}
              onPress={() =>
                router.push({
                  pathname: '/admin_search_users',
                  params: { openRole: item.role, openId: String(item.id) },
                })
              }
            >
              <Avatar uri={item.profile_image} name={item.full_name} size={46} style={{ marginRight: 12 }} />
              <View style={{ flex: 1 }}>
                <Text style={styles.name}>{item.full_name}</Text>
                <View style={styles.roleBadge}>
                  <Text style={styles.roleText}>{displayLabel(item.role_label)} • {item.display_id}</Text>
                </View>
                <Text style={styles.meta}>
                  {item.report_count} {item.report_count === 1 ? ui("report") : ui("reports")} {ui("• Last:")} {item.latest_report_at ? item.latest_report_at.slice(0, 10) : '—'} {ui("• Status:")} {displayLabel(item.account_status)}
                </Text>
              </View>
              <View style={[styles.riskBadge, item.risk_indicator === 'High Risk' && { backgroundColor: '#fee2e2' }]}>
                <Text style={[styles.riskText, item.risk_indicator === 'High Risk' && { color: '#dc2626' }]}>
                  {item.risk_indicator}
                </Text>
              </View>
              <Ionicons name="chevron-forward" size={18} color="#9ca3af" style={{ marginLeft: 4 }} />
            </TouchableOpacity>
          )}
        />
      )}
      </View>
      <AdminBottomNav currentTab="reported" />
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: '#f8f5ff' },
  filterBar: { flexDirection: 'row', gap: 8, paddingHorizontal: 16, paddingVertical: 10, backgroundColor: '#fff' },
  pill: { flex: 1, paddingVertical: 8, borderRadius: 18, backgroundColor: '#f3f4f6', alignItems: 'center' },
  pillActive: { backgroundColor: '#6F42C1' },
  pillText: { fontSize: 12, fontWeight: '600', color: '#4b5563' },
  pillTextActive: { color: '#fff' },
  card: {
    flexDirection: 'row', alignItems: 'center', backgroundColor: '#fff',
    borderRadius: 16, padding: 12, marginBottom: 10, borderWidth: 1, borderColor: '#ede9fe',
  },
  name: { fontSize: 14, fontWeight: '800', color: '#1f2937' },
  roleBadge: { alignSelf: 'flex-start', backgroundColor: '#f3e8ff', paddingHorizontal: 8, paddingVertical: 2, borderRadius: 8, marginTop: 3 },
  roleText: { fontSize: 11, fontWeight: '700', color: '#6F42C1' },
  meta: { fontSize: 11, color: '#6b7280', marginTop: 4 },
  riskBadge: { backgroundColor: '#ffedd5', paddingHorizontal: 9, paddingVertical: 4, borderRadius: 10 },
  riskText: { fontSize: 11, fontWeight: '700', color: '#c2410c' },
  centerBox: { alignItems: 'center', padding: 32 },
  errText: { color: '#dc2626', fontSize: 13, marginBottom: 10 },
  retryBtn: { backgroundColor: '#6F42C1', paddingHorizontal: 18, paddingVertical: 9, borderRadius: 10 },
  retryText: { color: '#fff', fontWeight: '700' },
  emptyText: { color: '#6b7280', fontSize: 13, marginTop: 10 },
});
