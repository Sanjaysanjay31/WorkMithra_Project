import { ui, useUiLanguage, displayLabel, localError } from '@/lib/ui';
import Avatar from '@/components/avatar';
import { AdminBottomNav, AdminScreenHeader } from '@/components/admin-portal-header';
import { authFetch, expectJson } from '@/lib/api';
import { Ionicons } from '@expo/vector-icons';
import { Stack, useLocalSearchParams, useRouter } from 'expo-router';
import React, { useCallback, useEffect, useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  FlatList,
  Modal,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';

type UserSummary = {
  id: number;
  display_id: string;
  role: 'user' | 'worker';
  role_label: string;
  full_name: string;
  skill?: string | null;
  phone_masked?: string | null;
  city?: string | null;
  profile_image?: string | null;
  aadhaar_verified?: boolean;
  account_status: string;
  is_active: boolean;
  total_bookings: number;
  completed_bookings: number;
  average_rating: number | null;
  complaint_count: number;
};

type UserDetail = {
  profile: UserSummary & {
    email_masked?: string | null;
    experience_years?: number | null;
    hourly_rate?: number | null;
    timings?: string | null;
    bio?: string | null;
    moderation_status?: string;
    suspended_until?: string | null;
    moderation_reason?: string | null;
  };
  bookings: { id: number; status: string; problem_description?: string | null; final_price?: number | null; estimated_price?: number | null; booking_date?: string | null }[];
  reviews: { id: number; rating: number; review_text?: string | null; created_at?: string | null }[];
  complaints: { id: number; complaint_code: string; direction: string; category: string; priority: string; status: string; created_at?: string | null }[];
  moderation_history: { id: number; action_type: string; reason: string; duration_days?: number | null; created_at?: string | null }[];
};

type DetailTab = 'profile' | 'bookings' | 'reviews' | 'complaints' | 'moderation';

function statusBadgeColors(status: string) {
  const s = (status || 'active').toLowerCase();
  if (s === 'active') return { bg: '#dcfce7', fg: '#166534', label: ui("Active") };
  if (s === 'warned') return { bg: '#fef3c7', fg: '#92400e', label: ui("Warned") };
  if (s === 'suspended') return { bg: '#ffedd5', fg: '#9a3412', label: ui("Suspended") };
  if (s === 'deactivated') return { bg: '#f3f4f6', fg: '#4b5563', label: ui("Deactivated") };
  if (s === 'blocked') return { bg: '#fee2e2', fg: '#991b1b', label: ui("Blocked") };
  return { bg: '#f3f4f6', fg: '#4b5563', label: status };
}

export default function AdminSearchUsersScreen() {
  useUiLanguage();
  const router = useRouter();
  const params = useLocalSearchParams<{ openRole?: string; openId?: string }>();
  const [query, setQuery] = useState('');
  const [roleFilter, setRoleFilter] = useState<'all' | 'user' | 'worker'>('all');
  const [items, setItems] = useState<UserSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState('');

  const [selected, setSelected] = useState<UserDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailTab, setDetailTab] = useState<DetailTab>('profile');
  const [verifying, setVerifying] = useState(false);

  const loadUsers = useCallback(async (skip = 0, append = false) => {
    if (append) setLoadingMore(true);
    else setLoading(true);
    setError('');
    try {
      const qs = new URLSearchParams();
      if (query.trim()) qs.set('q', query.trim());
      qs.set('role', roleFilter);
      qs.set('skip', String(skip));
      qs.set('limit', '20');
      const data = await expectJson<{ items: UserSummary[]; total: number }>(
        await authFetch(`/admin/users/search?${qs.toString()}`),
        'Could not search users',
      );
      setItems((prev) => (append ? [...prev, ...(data.items || [])] : (data.items || [])));
      setTotal(Number(data.total || 0));
    } catch (e: any) {
      setError(e?.message || 'Failed to load users');
    } finally {
      setLoading(false);
      setLoadingMore(false);
    }
  }, [query, roleFilter]);

  useEffect(() => {
    const timer = setTimeout(() => { void loadUsers(0, false); }, query ? 300 : 0);
    return () => clearTimeout(timer);
  }, [loadUsers, query]);

  const openDetail = useCallback(async (role: string, id: number) => {
    setDetailLoading(true);
    setDetailTab('profile');
    try {
      const detail = await expectJson<UserDetail>(
        await authFetch(`/admin/users/${role}/${id}`),
        'Could not load user profile',
      );
      setSelected(detail);
    } catch (e: any) {
      Alert.alert(ui("Error"), localError(e?.message || 'Could not load details'));
    } finally {
      setDetailLoading(false);
    }
  }, []);

  useEffect(() => {
    if (params.openRole && params.openId && (params.openRole === 'user' || params.openRole === 'worker')) {
      const idNum = Number(params.openId);
      if (idNum > 0) void openDetail(params.openRole, idNum);
    }
  }, [params.openRole, params.openId, openDetail]);

  const toggleWorkerVerify = async () => {
    if (!selected || selected.profile.role !== 'worker') return;
    const nextVal = !selected.profile.aadhaar_verified;
    setVerifying(true);
    try {
      await expectJson(
        await authFetch(`/admin/workers/${selected.profile.id}/verify`, {
          method: 'PATCH',
          json: { aadhaar_verified: nextVal },
        }),
        'Could not update verification',
      );
      await openDetail('worker', selected.profile.id);
      void loadUsers(0, false);
    } catch (e: any) {
      Alert.alert(ui("Error"), localError(e?.message || 'Verification update failed'));
    } finally {
      setVerifying(false);
    }
  };

  return (
    <View style={styles.screen}>
      <Stack.Screen options={{ headerShown: false }} />
      <AdminScreenHeader title={ui("Search Users")} subtitle={ui("Find and review customer & worker accounts")} />

      <View style={styles.controls}>
        <View style={styles.searchBar}>
          <Ionicons name="search" size={18} color="#9ca3af" />
          <TextInput
            style={styles.searchInput}
            accessibilityLabel={ui("Search by name, mobile or ID...")} placeholder={ui("Search by name, mobile or ID...")}
            placeholderTextColor="#9ca3af"
            value={query}
            onChangeText={setQuery}
            autoCapitalize="none"
          />
          {query ? (
            <TouchableOpacity accessibilityRole="button" onPress={() => setQuery('')}>
              <Ionicons name="close-circle" size={18} color="#9ca3af" />
            </TouchableOpacity>
          ) : null}
        </View>

        <View style={styles.filterRow}>
          {(['all', 'user', 'worker'] as const).map((r) => {
            const active = roleFilter === r;
            const label = r === 'all' ? 'All' : r === 'user' ? 'Customers' : 'Workers';
            return (
              <TouchableOpacity accessibilityRole="button"
                key={r}
                style={[styles.filterPill, active && styles.filterPillActive]}
                onPress={() => setRoleFilter(r)}
              >
                <Text style={[styles.filterPillText, active && styles.filterPillTextActive]}>{displayLabel(label)}</Text>
              </TouchableOpacity>
            );
          })}
        </View>
      </View>

      <View style={{ flex: 1 }}>
      {loading ? (
        <ActivityIndicator size="large" color="#6F42C1" style={{ marginTop: 32 }} />
      ) : error ? (
        <View style={styles.centerBox}>
          <Text style={styles.errText}>{localError(error)}</Text>
          <TouchableOpacity accessibilityRole="button" style={styles.retryBtn} onPress={() => void loadUsers(0, false)}>
            <Text style={styles.retryText}>{ui("Retry")}</Text>
          </TouchableOpacity>
        </View>
      ) : items.length === 0 ? (
        <View style={styles.centerBox}>
          <Ionicons name="people-outline" size={36} color="#c4b5fd" />
          <Text style={styles.emptyText}>{ui("No matching users found")}</Text>
        </View>
      ) : (
        <FlatList
          data={items}
          keyExtractor={(item) => `${item.role}-${item.id}`}
          contentContainerStyle={{ padding: 16, paddingBottom: 80 }}
          renderItem={({ item }) => {
            const badge = statusBadgeColors(item.account_status);
            return (
              <TouchableOpacity accessibilityRole="button"
                style={styles.userCard}
                activeOpacity={0.8}
                onPress={() => void openDetail(item.role, item.id)}
              >
                <Avatar uri={item.profile_image} name={item.full_name} size={46} style={{ marginRight: 12 }} />
                <View style={{ flex: 1 }}>
                  <View style={styles.cardTopRow}>
                    <Text style={styles.userName} numberOfLines={1}>{item.full_name}</Text>
                    <View style={[styles.roleChip, item.role === 'worker' ? styles.roleWorker : styles.roleUser]}>
                      <Text style={[styles.roleChipText, item.role === 'worker' ? styles.roleWorkerText : styles.roleUserText]}>
                        {displayLabel(item.role_label)}
                      </Text>
                    </View>
                  </View>
                  <Text style={styles.subMeta}>
                    {item.display_id} • {item.total_bookings} {ui("bookings")}{item.complaint_count > 0 ? ' • ' + ui('{n} reports', {n:item.complaint_count}) : ''}
                  </Text>
                </View>
                <View style={styles.rightMeta}>
                  {item.average_rating != null ? (
                    <Text style={styles.ratingText}>⭐ {item.average_rating.toFixed(1)}</Text>
                  ) : null}
                  <View style={[styles.statusBadge, { backgroundColor: badge.bg }]}>
                    <Text style={[styles.statusText, { color: badge.fg }]}>{badge.label}</Text>
                  </View>
                </View>
                <Ionicons name="chevron-forward" size={18} color="#9ca3af" style={{ marginLeft: 4 }} />
              </TouchableOpacity>
            );
          }}
          ListFooterComponent={
            items.length < total ? (
              <TouchableOpacity accessibilityRole="button"
                style={styles.loadMoreBtn}
                disabled={loadingMore}
                onPress={() => void loadUsers(items.length, true)}
              >
                {loadingMore ? <ActivityIndicator color="#6F42C1" /> : <Text style={styles.loadMoreText}>{ui("Load More")}</Text>}
              </TouchableOpacity>
            ) : null
          }
        />
      )}

      {/* Detailed Profile Modal (5 Tabs — constrained to mobile app frame width on desktop) */}
      <Modal visible={detailLoading || !!selected} animationType="slide" transparent onRequestClose={() => setSelected(null)}>
        <View style={styles.modalBackdrop}>
          <View testID="user-detail-modal-sheet" style={styles.modalSheet}>
            <View style={styles.modalHeader}>
              <Text style={styles.modalTitle}>
                {selected ? `${selected.profile.full_name} (${selected.profile.display_id})` : ui("Loading Profile...")}
              </Text>
              <TouchableOpacity accessibilityRole="button" onPress={() => setSelected(null)}>
                <Ionicons name="close" size={24} color="#374151" />
              </TouchableOpacity>
            </View>

            {detailLoading || !selected ? (
              <ActivityIndicator size="large" color="#6F42C1" style={{ marginVertical: 40 }} />
            ) : (
              <>
                <ScrollView
                  horizontal
                  showsHorizontalScrollIndicator={false}
                  style={styles.tabsScroll}
                  contentContainerStyle={styles.tabsContent}
                >
                  {(
                    [
                      ['profile', 'Profile Details'],
                      ['bookings', ui("Booking History ({count})", { count: selected.bookings.length })],
                      ['reviews', ui("Ratings & Reviews ({count})", { count: selected.reviews.length })],
                      ['complaints', ui("Complaints ({count})", { count: selected.complaints.length })],
                      ['moderation', ui("Moderation History ({count})", { count: selected.moderation_history.length })],
                    ] as [DetailTab, string][]
                  ).map(([key, label]) => (
                    <TouchableOpacity accessibilityRole="button"
                      key={key}
                      style={[styles.detailTab, detailTab === key && styles.detailTabActive]}
                      onPress={() => setDetailTab(key)}
                    >
                      <Text style={[styles.detailTabText, detailTab === key && styles.detailTabTextActive]}>{displayLabel(label)}</Text>
                    </TouchableOpacity>
                  ))}
                </ScrollView>

                <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 16, paddingBottom: 30 }}>
                  {detailTab === 'profile' && (
                    <View style={styles.sectionCard}>
                      <InfoRow label={ui("Role")} value={displayLabel(selected.profile.role_label)} />
                      <InfoRow label={ui("Display ID")} value={selected.profile.display_id} />
                      <InfoRow label={ui("Account Status")} value={displayLabel(selected.profile.moderation_status || selected.profile.account_status)} />
                      <InfoRow label={ui("Phone (masked)")} value={selected.profile.phone_masked || '—'} />
                      <InfoRow label={ui("Email (masked)")} value={selected.profile.email_masked || '—'} />
                      <InfoRow label={ui("City / Area")} value={selected.profile.city || '—'} />
                      {selected.profile.role === 'worker' && (
                        <>
                          <InfoRow label={ui("Skill")} value={selected.profile.skill || '—'} />
                          <InfoRow label={ui("Experience")} value={selected.profile.experience_years != null ? ui("{n} yrs", { n: selected.profile.experience_years }) : '—'} />
                          <InfoRow label={ui("Hourly Rate")} value={selected.profile.hourly_rate != null ? `₹${selected.profile.hourly_rate}` : '—'} />
                          <InfoRow label={ui("Aadhaar Verified")} value={selected.profile.aadhaar_verified ? ui("Verified") : ui("Unverified")} />
                        </>
                      )}
                      {selected.profile.moderation_reason ? (
                        <InfoRow label={ui("Latest Mod Reason")} value={selected.profile.moderation_reason} />
                      ) : null}

                      <View style={styles.actionRow}>
                        {selected.profile.role === 'worker' && (
                          <TouchableOpacity accessibilityRole="button"
                            style={[styles.actionBtn, { backgroundColor: '#10b981' }]}
                            disabled={verifying}
                            onPress={() => void toggleWorkerVerify()}
                          >
                            <Ionicons name="shield-checkmark-outline" size={16} color="#fff" />
                            <Text style={styles.actionBtnText}>
                              {selected.profile.aadhaar_verified ? ui("Revoke Verify") : ui("Verify Worker")}
                            </Text>
                          </TouchableOpacity>
                        )}
                        <TouchableOpacity accessibilityRole="button"
                          style={[styles.actionBtn, { backgroundColor: '#6F42C1' }]}
                          onPress={() => {
                            const p = selected.profile;
                            setSelected(null);
                            router.push({
                              pathname: '/admin_moderation',
                              params: {
                                targetId: String(p.id),
                                targetRole: p.role,
                                targetName: p.full_name,
                              },
                            });
                          }}
                        >
                          <Ionicons name="hammer-outline" size={16} color="#fff" />
                          <Text style={styles.actionBtnText}>{ui("Moderate Account")}</Text>
                        </TouchableOpacity>
                      </View>
                    </View>
                  )}

                  {detailTab === 'bookings' && (
                    selected.bookings.length === 0 ? <EmptyMini text={ui("No bookings found")} /> :
                    selected.bookings.map((b) => (
                      <View key={b.id} style={styles.miniCard}>
                        <Text style={styles.miniTitle}>{ui("Booking #")}{b.id} • {displayLabel(b.status)}</Text>
                        <Text style={styles.miniSub}>{b.problem_description || ui("Service booking")}</Text>
                        <Text style={styles.miniMeta}>{ui("Amount: ₹")}{b.final_price ?? b.estimated_price ?? '—'} • {b.booking_date || ui("No date")}
                        </Text>
                      </View>
                    ))
                  )}

                  {detailTab === 'reviews' && (
                    selected.reviews.length === 0 ? <EmptyMini text={ui("No ratings or reviews yet")} /> :
                    selected.reviews.map((r) => (
                      <View key={r.id} style={styles.miniCard}>
                        <Text style={styles.miniTitle}>⭐ {r.rating.toFixed(1)}</Text>
                        {r.review_text ? <Text style={styles.miniSub}>{r.review_text}</Text> : null}
                        <Text style={styles.miniMeta}>{r.created_at ? r.created_at.slice(0, 10) : ''}</Text>
                      </View>
                    ))
                  )}

                  {detailTab === 'complaints' && (
                    selected.complaints.length === 0 ? <EmptyMini text={ui("No complaints associated with this user")} /> :
                    selected.complaints.map((c) => (
                      <View key={c.id} style={styles.miniCard}>
                        <Text style={styles.miniTitle}>{c.complaint_code} ({displayLabel(c.direction)}) • {displayLabel(c.status)}</Text>
                        <Text style={styles.miniSub}>{displayLabel(c.category)} {ui("• Priority:")} {displayLabel(c.priority)}</Text>
                        <Text style={styles.miniMeta}>{c.created_at ? c.created_at.slice(0, 10) : ''}</Text>
                      </View>
                    ))
                  )}

                  {detailTab === 'moderation' && (
                    selected.moderation_history.length === 0 ? <EmptyMini text={ui("No moderation actions on record")} /> :
                    selected.moderation_history.map((m) => (
                      <View key={m.id} style={styles.miniCard}>
                        <Text style={styles.miniTitle}>{displayLabel(m.action_type.toUpperCase())}{m.duration_days ? ' (' + ui('{n} days', {n:m.duration_days}) + ')' : ''}</Text>
                        <Text style={styles.miniSub}>{m.reason}</Text>
                        <Text style={styles.miniMeta}>{m.created_at ? m.created_at.slice(0, 16).replace('T', ' ') : ''}</Text>
                      </View>
                    ))
                  )}
                </ScrollView>
              </>
            )}
          </View>
        </View>
      </Modal>
      </View>
      <AdminBottomNav currentTab="users" />
    </View>
  );
}

function InfoRow({ label, value }: { label: string; value: string }) {
  return (
    <View style={styles.infoRow}>
      <Text style={styles.infoLabel}>{displayLabel(label)}</Text>
      <Text style={styles.infoValue}>{value}</Text>
    </View>
  );
}

function EmptyMini({ text }: { text: string }) {
  return <Text style={styles.emptyText}>{text}</Text>;
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: '#f8f5ff' },
  controls: { backgroundColor: '#fff', paddingHorizontal: 16, paddingBottom: 12, paddingTop: 10 },
  searchBar: {
    flexDirection: 'row', alignItems: 'center', gap: 8,
    backgroundColor: '#f3f4f6', borderRadius: 22, paddingHorizontal: 14, height: 42,
  },
  searchInput: { flex: 1, fontSize: 14, color: '#111827' },
  filterRow: { flexDirection: 'row', gap: 8, marginTop: 10 },
  filterPill: {
    flex: 1, paddingVertical: 8, borderRadius: 18, backgroundColor: '#f3f4f6', alignItems: 'center',
  },
  filterPillActive: { backgroundColor: '#6F42C1' },
  filterPillText: { fontSize: 13, fontWeight: '600', color: '#4b5563' },
  filterPillTextActive: { color: '#fff' },
  userCard: {
    flexDirection: 'row', alignItems: 'center', backgroundColor: '#fff',
    borderRadius: 16, padding: 12, marginBottom: 10, borderWidth: 1, borderColor: '#ede9fe',
  },
  cardTopRow: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  userName: { fontSize: 14, fontWeight: '800', color: '#1f2937', flexShrink: 1 },
  roleChip: { paddingHorizontal: 8, paddingVertical: 2, borderRadius: 10 },
  roleUser: { backgroundColor: '#f3e8ff' },
  roleWorker: { backgroundColor: '#ede9fe' },
  roleChipText: { fontSize: 10, fontWeight: '700' },
  roleUserText: { color: '#6F42C1' },
  roleWorkerText: { color: '#5b21b6' },
  subMeta: { fontSize: 12, color: '#6b7280', marginTop: 3 },
  rightMeta: { alignItems: 'flex-end', gap: 4 },
  ratingText: { fontSize: 12, fontWeight: '700', color: '#d97706' },
  statusBadge: { paddingHorizontal: 8, paddingVertical: 3, borderRadius: 10 },
  statusText: { fontSize: 11, fontWeight: '700' },
  centerBox: { alignItems: 'center', justifyContent: 'center', padding: 32 },
  errText: { color: '#dc2626', fontSize: 13, textAlign: 'center', marginBottom: 10 },
  retryBtn: { backgroundColor: '#6F42C1', paddingHorizontal: 18, paddingVertical: 9, borderRadius: 10 },
  retryText: { color: '#fff', fontWeight: '700' },
  emptyText: { color: '#6b7280', fontSize: 13, textAlign: 'center', marginTop: 10 },
  loadMoreBtn: { alignSelf: 'center', marginTop: 8, paddingHorizontal: 20, paddingVertical: 10, borderRadius: 20, backgroundColor: '#ede9fe' },
  loadMoreText: { color: '#6F42C1', fontWeight: '700', fontSize: 13 },
  modalBackdrop: {
    flex: 1,
    backgroundColor: 'rgba(17,24,39,0.5)',
    justifyContent: 'flex-end',
    alignItems: 'center',
  },
  modalSheet: {
    width: '100%',
    maxWidth: 390,
    backgroundColor: '#fff',
    borderTopLeftRadius: 24,
    borderTopRightRadius: 24,
    height: '86%',
    maxHeight: 720,
    overflow: 'hidden',
  },
  modalHeader: {
    flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center',
    padding: 16, borderBottomWidth: 1, borderBottomColor: '#f3f4f6',
  },
  modalTitle: { fontSize: 16, fontWeight: '800', color: '#1f2937', flex: 1, marginRight: 8 },
  tabsScroll: { flexGrow: 0, maxHeight: 46, borderBottomWidth: 1, borderBottomColor: '#f3f4f6' },
  tabsContent: { paddingHorizontal: 12, alignItems: 'center' },
  detailTab: { paddingHorizontal: 12, paddingVertical: 12, borderBottomWidth: 2, borderBottomColor: 'transparent', flexShrink: 0 },
  detailTabActive: { borderBottomColor: '#6F42C1' },
  detailTabText: { fontSize: 12, fontWeight: '700', color: '#6b7280' },
  detailTabTextActive: { color: '#6F42C1' },
  sectionCard: { backgroundColor: '#fafafa', borderRadius: 14, padding: 14, borderWidth: 1, borderColor: '#ede9fe' },
  infoRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 10, paddingVertical: 8, borderBottomWidth: 1, borderBottomColor: '#f3f4f6' },
  infoLabel: { fontSize: 12, color: '#6b7280', fontWeight: '600', flexShrink: 0 },
  infoValue: { fontSize: 13, color: '#111827', fontWeight: '700', flexShrink: 1, maxWidth: '58%', textAlign: 'right' },
  actionRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 10, marginTop: 14 },
  actionBtn: { flex: 1, minWidth: 132, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 6, paddingHorizontal: 10, paddingVertical: 11, borderRadius: 12 },
  actionBtnText: { color: '#fff', fontWeight: '700', fontSize: 12, textAlign: 'center' },
  miniCard: { backgroundColor: '#fff', borderRadius: 12, padding: 12, marginBottom: 10, borderWidth: 1, borderColor: '#ede9fe' },
  miniTitle: { fontSize: 13, fontWeight: '800', color: '#1f2937' },
  miniSub: { fontSize: 12, color: '#374151', marginTop: 4 },
  miniMeta: { fontSize: 11, color: '#6b7280', marginTop: 4 },
});
