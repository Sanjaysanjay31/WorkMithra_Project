import { ui, useUiLanguage, displayLabel, localError, localMessage } from '@/lib/ui';
import { AdminBottomNav, AdminScreenHeader } from '@/components/admin-portal-header';
import { authFetch, expectJson } from '@/lib/api';
import { Ionicons } from '@expo/vector-icons';
import { Stack } from 'expo-router';
import React, { useCallback, useEffect, useState } from 'react';
import {
  ActivityIndicator,
  FlatList,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';

type AuditEntry = {
  id: number;
  actor_id: number | null;
  actor_role: string;
  actor_label: string;
  action: string;
  description: string | null;
  resource_type: string | null;
  resource_id: string | null;
  result: 'success' | 'failure' | 'denied';
  ip_address: string | null;
  created_at: string | null;
};

function iconForAction(action: string, result: string): {
  name: React.ComponentProps<typeof Ionicons>['name'];
  bg: string;
  fg: string;
} {
  if (result === 'denied' || result === 'failure') {
    return { name: 'alert-circle', bg: '#fee2e2', fg: '#dc2626' };
  }
  if (action.startsWith('moderation.')) {
    if (action.includes('warning')) return { name: 'person', bg: '#dbeafe', fg: '#2563eb' };
    if (action.includes('block')) return { name: 'ban', bg: '#ffedd5', fg: '#ea580c' };
    return { name: 'shield-checkmark', bg: '#ede9fe', fg: '#6F42C1' };
  }
  if (action.startsWith('complaint.')) return { name: 'checkmark-circle', bg: '#dcfce7', fg: '#16a34a' };
  if (action.startsWith('auth.')) return { name: 'key', bg: '#f3e8ff', fg: '#6F42C1' };
  return { name: 'information-circle', bg: '#f3e8ff', fg: '#7c3aed' };
}

function formatAuditTime(iso: string | null): string {
  if (!iso) return '';
  try {
    const dt = new Date(iso.endsWith('Z') ? iso : `${iso}Z`);
    return dt.toLocaleString(undefined, {
      day: '2-digit',
      month: 'short',
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch {
    return iso.slice(0, 16).replace('T', ' ');
  }
}

export default function AdminAuditLogsScreen() {
  useUiLanguage();
  const [days, setDays] = useState<'7' | '30' | 'all'>('30');
  const [showFilters, setShowFilters] = useState(false);
  const [actionFilter, setActionFilter] = useState('');
  const [actorRoleFilter, setActorRoleFilter] = useState<'all' | 'admin' | 'worker' | 'user'>('all');
  const [targetFilter, setTargetFilter] = useState('');
  const [resultFilter, setResultFilter] = useState<'all' | 'success' | 'failure' | 'denied'>('all');

  const [items, setItems] = useState<AuditEntry[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState('');

  const loadLogs = useCallback(async (skip = 0, append = false) => {
    if (append) setLoadingMore(true);
    else setLoading(true);
    setError('');
    try {
      const qs = new URLSearchParams();
      if (days !== 'all') qs.set('days', days);
      if (actionFilter.trim()) qs.set('action', actionFilter.trim());
      if (actorRoleFilter !== 'all') qs.set('actor_role', actorRoleFilter);
      if (targetFilter.trim()) qs.set('target_id', targetFilter.trim());
      if (resultFilter !== 'all') qs.set('result', resultFilter);
      qs.set('skip', String(skip));
      qs.set('limit', '20');

      const data = await expectJson<{ items: AuditEntry[]; total: number }>(
        await authFetch(`/admin/audit-logs?${qs.toString()}`),
        'Could not load audit logs',
      );
      setItems((prev) => (append ? [...prev, ...(data.items || [])] : (data.items || [])));
      setTotal(Number(data.total || 0));
    } catch (e: any) {
      setError(e?.message || 'Could not load audit logs');
    } finally {
      setLoading(false);
      setLoadingMore(false);
    }
  }, [days, actionFilter, actorRoleFilter, targetFilter, resultFilter]);

  useEffect(() => {
    const timer = setTimeout(() => { void loadLogs(0, false); }, 150);
    return () => clearTimeout(timer);
  }, [loadLogs]);

  return (
    <View style={styles.screen}>
      <Stack.Screen options={{ headerShown: false }} />
      <AdminScreenHeader
        title={ui("Audit Logs")}
        subtitle={ui("Track all important admin actions and system events.")}
        rightAction={
          <TouchableOpacity accessibilityRole="button"
            accessibilityLabel={ui("Toggle audit log filters")}
            style={[styles.filterIconBtn, showFilters && styles.filterIconBtnActive]}
            onPress={() => setShowFilters((v) => !v)}
          >
            <Ionicons name="funnel-outline" size={18} color={showFilters ? "#fff" : "#6F42C1"} />
          </TouchableOpacity>
        }
      />

      {/* Date range chips */}
      <View style={styles.dateRow}>
        {(['7', '30', 'all'] as const).map((d) => {
          const active = days === d;
          const label = d === '7' ? 'Last 7 Days' : d === '30' ? 'Last 30 Days' : 'All Time';
          return (
            <TouchableOpacity accessibilityRole="button" key={d} style={[styles.datePill, active && styles.datePillActive]} onPress={() => setDays(d)}>
              <Ionicons name="calendar-outline" size={13} color={active ? "#fff" : "#6F42C1"} />
              <Text style={[styles.dateText, active && styles.dateTextActive]}>{displayLabel(label)}</Text>
            </TouchableOpacity>
          );
        })}
      </View>

      {showFilters && (
        <View style={styles.filterPanel}>
          <View style={styles.filterInputsRow}>
            <TextInput
              style={[styles.input, { flex: 1 }]}
              accessibilityLabel={ui("Action (e.g. moderation, auth.login)")} placeholder={ui("Action (e.g. moderation, auth.login)")}
              value={actionFilter}
              onChangeText={setActionFilter}
              autoCapitalize="none"
            />
            <TextInput
              style={[styles.input, { flex: 1 }]}
              accessibilityLabel={ui("Target user/resource ID")} placeholder={ui("Target user/resource ID")}
              value={targetFilter}
              onChangeText={setTargetFilter}
              autoCapitalize="none"
            />
          </View>
          <View style={styles.chipRow}>
            {(['all', 'admin', 'worker', 'user'] as const).map((r) => (
              <TouchableOpacity accessibilityRole="button"
                key={r}
                style={[styles.miniChip, actorRoleFilter === r && styles.miniChipActive]}
                onPress={() => setActorRoleFilter(r)}
              >
                <Text style={[styles.miniChipText, actorRoleFilter === r && styles.miniChipTextActive]}>{ui("Actor:")} {displayLabel(r)}
                </Text>
              </TouchableOpacity>
            ))}
          </View>
          <View style={styles.chipRow}>
            {(['all', 'success', 'failure', 'denied'] as const).map((res) => (
              <TouchableOpacity accessibilityRole="button"
                key={res}
                style={[styles.miniChip, resultFilter === res && styles.miniChipActive]}
                onPress={() => setResultFilter(res)}
              >
                <Text style={[styles.miniChipText, resultFilter === res && styles.miniChipTextActive]}>{ui("Result:")} {displayLabel(res)}
                </Text>
              </TouchableOpacity>
            ))}
          </View>
        </View>
      )}

      <View style={{ flex: 1 }}>
      {loading ? (
        <ActivityIndicator size="large" color="#6F42C1" style={{ marginTop: 32 }} />
      ) : error ? (
        <View style={styles.centerBox}>
          <Text style={styles.errText}>{localError(error)}</Text>
          <TouchableOpacity accessibilityRole="button" style={styles.retryBtn} onPress={() => void loadLogs(0, false)}>
            <Text style={styles.retryText}>{ui("Retry")}</Text>
          </TouchableOpacity>
        </View>
      ) : items.length === 0 ? (
        <View style={styles.centerBox}>
          <Ionicons name="document-text-outline" size={36} color="#c4b5fd" />
          <Text style={styles.emptyText}>{ui("No audit log entries match these filters")}</Text>
        </View>
      ) : (
        <FlatList
          data={items}
          keyExtractor={(item) => String(item.id)}
          contentContainerStyle={{ padding: 16, paddingBottom: 80 }}
          renderItem={({ item }) => {
            const ic = iconForAction(item.action, item.result);
            return (
              <View style={styles.card}>
                <View style={[styles.iconCircle, { backgroundColor: ic.bg }]}>
                  <Ionicons name={ic.name} size={18} color={ic.fg} />
                </View>
                <View style={{ flex: 1 }}>
                  <View style={styles.cardHead}>
                    <Text style={styles.actorText} numberOfLines={1}>
                      {displayLabel(item.actor_role.charAt(0).toUpperCase() + item.actor_role.slice(1))}: {item.actor_label}
                    </Text>
                    <Text style={styles.timeText}>{formatAuditTime(item.created_at)}</Text>
                  </View>
                  <Text style={styles.descText}>{item.description ? localMessage(item.description) : displayLabel(item.action)}</Text>
                  <View style={styles.cardFoot}>
                    {item.resource_id ? (
                      <Text style={styles.targetText}>{ui("Target:")} {item.resource_id}</Text>
                    ) : (
                      <Text style={styles.targetText}>{displayLabel(item.action)}</Text>
                    )}
                    <View
                      style={[
                        styles.resBadge,
                        item.result === 'success'
                          ? { backgroundColor: '#dcfce7' }
                          : { backgroundColor: '#fee2e2' },
                      ]}
                    >
                      <Text
                        style={[
                          styles.resText,
                          { color: item.result === 'success' ? '#166534' : '#dc2626' },
                        ]}
                      >
                        {item.result}
                      </Text>
                    </View>
                  </View>
                </View>
              </View>
            );
          }}
          ListFooterComponent={
            items.length < total ? (
              <TouchableOpacity accessibilityRole="button" style={styles.loadMoreBtn} disabled={loadingMore} onPress={() => void loadLogs(items.length, true)}>
                {loadingMore ? <ActivityIndicator color="#6F42C1" /> : <Text style={styles.loadMoreText}>{ui("Load More")}</Text>}
              </TouchableOpacity>
            ) : null
          }
        />
      )}
      </View>
      <AdminBottomNav currentTab="audit_logs" />
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: '#f8f5ff' },
  filterIconBtn: {
    width: 36, height: 36, borderRadius: 18, backgroundColor: '#f0e6ff',
    alignItems: 'center', justifyContent: 'center',
  },
  filterIconBtnActive: { backgroundColor: '#6F42C1' },
  dateRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, paddingHorizontal: 16, paddingVertical: 10, backgroundColor: '#fff' },
  datePill: {
    flexDirection: 'row', alignItems: 'center', gap: 5,
    paddingHorizontal: 12, paddingVertical: 7, borderRadius: 16, backgroundColor: '#f3e8ff',
  },
  datePillActive: { backgroundColor: '#6F42C1' },
  dateText: { fontSize: 12, fontWeight: '700', color: '#6F42C1' },
  dateTextActive: { color: '#fff' },
  filterPanel: { backgroundColor: '#fff', paddingHorizontal: 16, paddingBottom: 12, borderBottomWidth: 1, borderBottomColor: '#f3e8ff', gap: 8 },
  filterInputsRow: { flexDirection: 'row', gap: 8 },
  input: { backgroundColor: '#f9fafb', borderWidth: 1, borderColor: '#e5e7eb', borderRadius: 10, paddingHorizontal: 10, paddingVertical: 7, fontSize: 12, color: '#111827' },
  chipRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
  miniChip: { paddingHorizontal: 10, paddingVertical: 5, borderRadius: 12, backgroundColor: '#f3f4f6' },
  miniChipActive: { backgroundColor: '#6F42C1' },
  miniChipText: { fontSize: 11, fontWeight: '600', color: '#4b5563' },
  miniChipTextActive: { color: '#fff' },
  card: {
    flexDirection: 'row', gap: 12, backgroundColor: '#fff', borderRadius: 16,
    padding: 13, marginBottom: 10, borderWidth: 1, borderColor: '#ede9fe', alignItems: 'flex-start',
  },
  iconCircle: { width: 38, height: 38, borderRadius: 19, alignItems: 'center', justifyContent: 'center' },
  cardHead: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 8 },
  actorText: { flex: 1, fontSize: 13, fontWeight: '800', color: '#1f2937' },
  timeText: { fontSize: 11, color: '#6b7280' },
  descText: { fontSize: 13, color: '#374151', marginTop: 3 },
  cardFoot: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginTop: 6 },
  targetText: { fontSize: 11, color: '#6b7280', fontWeight: '600' },
  resBadge: { paddingHorizontal: 8, paddingVertical: 2, borderRadius: 8 },
  resText: { fontSize: 10, fontWeight: '700', textTransform: 'capitalize' },
  centerBox: { alignItems: 'center', padding: 32 },
  errText: { color: '#dc2626', fontSize: 13, marginBottom: 10 },
  retryBtn: { backgroundColor: '#6F42C1', paddingHorizontal: 18, paddingVertical: 9, borderRadius: 10 },
  retryText: { color: '#fff', fontWeight: '700' },
  emptyText: { color: '#6b7280', fontSize: 13, marginTop: 10 },
  loadMoreBtn: { alignSelf: 'center', marginTop: 8, paddingHorizontal: 20, paddingVertical: 10, borderRadius: 20, backgroundColor: '#ede9fe' },
  loadMoreText: { color: '#6F42C1', fontWeight: '700', fontSize: 13 },
});
