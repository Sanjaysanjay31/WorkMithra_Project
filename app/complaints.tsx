import { ui, useUiLanguage, displayLabel, localError } from '@/lib/ui';
import { authFetch, expectJson, getAuth } from '@/lib/api';
import { pickImageWithPreview } from '@/lib/image-picker';
import { BookingResponse } from '@/lib/types';
import { uploadMultipart } from '@/lib/upload';
import { Ionicons } from '@expo/vector-icons';
import { Stack, useLocalSearchParams, useRouter } from 'expo-router';
import React, { useCallback, useEffect, useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  Image,
  KeyboardAvoidingView,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';

type MyComplaint = {
  id: number;
  complaint_code: string;
  reported_id: number;
  reported_role: 'user' | 'worker';
  reported_name: string;
  booking_id: number | null;
  category: string;
  priority: 'low' | 'medium' | 'high';
  description: string;
  evidence_urls: string[];
  status: string;
  resolution_message?: string | null;
  created_at: string | null;
};

const CUSTOMER_CATEGORIES = [
  'Poor service quality',
  'Worker did not arrive',
  'Unprofessional behaviour',
  'Payment dispute',
  'Harassment or misconduct',
  'Fraudulent activity',
  'Other',
];

const WORKER_CATEGORIES = [
  'Customer harassment',
  'Fake bookings',
  'Repeated cancellations',
  'Payment refusal or delay',
  'Abusive communication',
  'Fraudulent activity',
  'Other',
];

function statusColors(s: string) {
  if (s === 'resolved') return { bg: '#dcfce7', fg: '#166534', label: ui("Resolved") };
  if (s === 'action_taken') return { bg: '#ede9fe', fg: '#6F42C1', label: ui("Action Taken") };
  if (s === 'under_review') return { bg: '#e0e7ff', fg: '#4338ca', label: ui("Under Review") };
  if (s === 'dismissed') return { bg: '#f3f4f6', fg: '#4b5563', label: ui("Dismissed") };
  return { bg: '#ede9fe', fg: '#6F42C1', label: ui("Submitted") };
}

export default function ComplaintsScreen() {
  useUiLanguage();
  const router = useRouter();
  const params = useLocalSearchParams<{
    bookingId?: string;
    reportedId?: string;
    reportedRole?: string;
    reportedName?: string;
    tab?: string;
  }>();

  const initialTab = params.tab === 'raise' || params.bookingId || params.reportedId ? 'raise' : 'mine';
  const [tab, setTab] = useState<'mine' | 'raise'>(initialTab);
  const [myRole, setMyRole] = useState<'user' | 'worker'>('user');

  // My complaints list
  const [complaints, setComplaints] = useState<MyComplaint[]>([]);
  const [loadingList, setLoadingList] = useState(true);
  const [listError, setListError] = useState('');

  // Raise complaint form
  const [bookings, setBookings] = useState<BookingResponse[]>([]);
  const [selectedBookingId, setSelectedBookingId] = useState<string>(params.bookingId ? String(params.bookingId) : '');
  const [reportedId, setReportedId] = useState<string>(params.reportedId ? String(params.reportedId) : '');
  const [reportedRole, setReportedRole] = useState<'user' | 'worker'>(
    params.reportedRole === 'user' || params.reportedRole === 'worker' ? params.reportedRole : 'worker',
  );
  const [reportedName, setReportedName] = useState<string>(params.reportedName ? String(params.reportedName) : '');
  const [category, setCategory] = useState<string>('');
  const [priority, setPriority] = useState<'low' | 'medium' | 'high'>('medium');
  const [description, setDescription] = useState('');
  const [evidence, setEvidence] = useState<{ url: string; preview: string; path?: string; content_type?: string; file_size?: number }[]>([]);
  const [uploading, setUploading] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  const loadData = useCallback(async () => {
    setLoadingList(true);
    setListError('');
    try {
      const auth = await getAuth();
      const role: 'user' | 'worker' = auth?.role === 'worker' ? 'worker' : 'user';
      setMyRole(role);
      setReportedRole((prev) => (params.reportedRole === 'user' || params.reportedRole === 'worker' ? params.reportedRole : role === 'worker' ? 'user' : 'worker'));

      const [mine, bks] = await Promise.all([
        expectJson<MyComplaint[]>(await authFetch('/complaints/mine'), 'Could not load complaints'),
        expectJson<BookingResponse[]>(await authFetch('/bookings/?limit=100'), 'Could not load bookings').catch(() => []),
      ]);
      setComplaints(Array.isArray(mine) ? mine : []);
      setBookings(Array.isArray(bks) ? bks : []);
    } catch (e: any) {
      setListError(e?.message || 'Could not load complaints');
    } finally {
      setLoadingList(false);
    }
  }, [params.reportedRole]);

  useEffect(() => { void loadData(); }, [loadData]);

  const categories = myRole === 'worker' ? WORKER_CATEGORIES : CUSTOMER_CATEGORIES;
  useEffect(() => {
    if (!category || !categories.includes(category)) {
      setCategory(categories[0]);
    }
  }, [categories, category]);

  const selectBooking = (b: BookingResponse) => {
    setSelectedBookingId(String(b.id));
    if (myRole === 'worker') {
      setReportedId(String(b.user_id));
      setReportedRole('user');
      setReportedName(b.user?.full_name || `Customer #${b.user_id}`);
    } else {
      setReportedId(String(b.worker_id || ''));
      setReportedRole('worker');
      setReportedName(b.worker?.full_name || `Worker #${b.worker_id}`);
    }
  };

  const attachEvidence = async () => {
    if (uploading) return;
    if (evidence.length >= 5) {
      Alert.alert(ui("Limit reached"), ui("Up to 5 evidence images allowed."));
      return;
    }
    setUploading(true);
    try {
      const picked = await pickImageWithPreview();
      if (!picked) { setUploading(false); return; }
      const uploaded = await uploadMultipart<{ url: string; path?: string; content_type?: string; file_size?: number }>(
        '/complaints/upload-evidence',
        picked.part,
      );
      setEvidence((prev) => [...prev, { ...uploaded, preview: picked.preview }]);
    } catch (e: any) {
      Alert.alert(ui("Upload failed"), localError(e?.message || 'Could not upload evidence'));
    } finally {
      setUploading(false);
    }
  };

  const handleSubmit = async () => {
    const targetNum = Number(reportedId);
    if (!targetNum || Number.isNaN(targetNum)) {
      return Alert.alert(ui("Select booking"), ui("Please select a booking to identify the person you are reporting."));
    }
    if (!category.trim()) {
      return Alert.alert(ui("Category required"), ui("Select a complaint category."));
    }
    if (description.trim().length < 10) {
      return Alert.alert(ui("More details needed"), ui("Describe the issue in at least 10 characters."));
    }
    setSubmitting(true);
    try {
      const created = await expectJson<MyComplaint>(
        await authFetch('/complaints/', {
          method: 'POST',
          json: {
            reported_id: targetNum,
            reported_role: reportedRole,
            booking_id: selectedBookingId ? Number(selectedBookingId) : undefined,
            category: category.trim(),
            priority,
            description: description.trim(),
            evidence_urls: evidence.map((e) => e.url),
            evidence_items: evidence.map((e) => ({
              file_url: e.url,
              storage_path: e.path,
              content_type: e.content_type,
              file_size: e.file_size,
            })),
          },
        }),
        'Could not submit complaint',
      );
      setDescription('');
      setEvidence([]);
      setTab('mine');
      await loadData();
      Alert.alert(ui("Complaint Submitted"), ui("Reference ID: {id}", { id: created.complaint_code }));
    } catch (e: any) {
      Alert.alert(ui("Submission Failed"), localError(e?.message || 'Could not submit complaint'));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <View style={styles.screen}>
      <Stack.Screen options={{ headerShown: false }} />
      <View style={styles.header}>
        <TouchableOpacity accessibilityRole="button" style={styles.backBtn} onPress={() => (router.canGoBack() ? router.back() : router.replace(myRole === 'worker' ? '/worker_dashboard' : '/homePage'))}>
          <Ionicons name="arrow-back" size={20} color="#6F42C1" />
        </TouchableOpacity>
        <Text style={styles.title}>{ui("Complaints & Reports")}</Text>
      </View>

      <View style={styles.tabRow}>
        <TouchableOpacity accessibilityRole="button" style={[styles.tab, tab === 'mine' && styles.tabActive]} onPress={() => setTab('mine')}>
          <Text style={[styles.tabText, tab === 'mine' && styles.tabTextActive]}>{ui("My Complaints (")}{complaints.length})</Text>
        </TouchableOpacity>
        <TouchableOpacity accessibilityRole="button" style={[styles.tab, tab === 'raise' && styles.tabActive]} onPress={() => setTab('raise')}>
          <Text style={[styles.tabText, tab === 'raise' && styles.tabTextActive]}>{ui("Raise Complaint")}</Text>
        </TouchableOpacity>
      </View>

      {tab === 'mine' ? (
        loadingList ? (
          <ActivityIndicator size="large" color="#6F42C1" style={{ marginTop: 32 }} />
        ) : listError ? (
          <View style={styles.centerBox}>
            <Text style={styles.errText}>{localError(listError)}</Text>
            <TouchableOpacity accessibilityRole="button" style={styles.retryBtn} onPress={() => void loadData()}>
              <Text style={styles.retryText}>{ui("Retry")}</Text>
            </TouchableOpacity>
          </View>
        ) : complaints.length === 0 ? (
          <View style={styles.centerBox}>
            <Ionicons name="shield-checkmark-outline" size={38} color="#c4b5fd" />
            <Text style={styles.emptyText}>{ui("You have not filed any complaints.")}</Text>
            <TouchableOpacity accessibilityRole="button" style={styles.retryBtn} onPress={() => setTab('raise')}>
              <Text style={styles.retryText}>{ui("Raise a Complaint")}</Text>
            </TouchableOpacity>
          </View>
        ) : (
          <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 40 }}>
            {complaints.map((c) => {
              const st = statusColors(c.status);
              return (
                <View key={c.id} style={styles.card}>
                  <View style={styles.cardHead}>
                    <Text style={styles.code}>{c.complaint_code}</Text>
                    <View style={[styles.statusBadge, { backgroundColor: st.bg }]}>
                      <Text style={[styles.statusText, { color: st.fg }]}>{st.label}</Text>
                    </View>
                  </View>
                  <Text style={styles.cat}>{displayLabel(c.category)}</Text>
                  <Text style={styles.sub}>{ui("Reported:")} {c.reported_name} ({displayLabel(c.reported_role)}) {c.booking_id ? '• ' + ui('Booking #') + c.booking_id : ''}
                  </Text>
                  <Text style={styles.desc}>{c.description}</Text>
                  <Text style={styles.date}>{c.created_at ? c.created_at.slice(0, 10) : ''}</Text>
                  {c.resolution_message ? (
                    <View style={styles.resBox}>
                      <Text style={styles.resTitle}>{ui("Admin Resolution")}</Text>
                      <Text style={styles.resBody}>{c.resolution_message}</Text>
                    </View>
                  ) : null}
                </View>
              );
            })}
          </ScrollView>
        )
      ) : (
        <KeyboardAvoidingView style={{ flex: 1 }} behavior="padding">
          <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 50 }} keyboardShouldPersistTaps="handled">
            <Text style={styles.label}>{ui("Select Related Booking (Auto-fills Complaint Against)")}</Text>
            {bookings.length === 0 ? (
              <Text style={styles.helper}>{ui("No bookings found yet. You can only report someone you booked with.")}</Text>
            ) : (
              <ScrollView horizontal showsHorizontalScrollIndicator={false} style={{ marginBottom: 10 }}>
                {bookings.map((b) => {
                  const active = selectedBookingId === String(b.id);
                  const counterpart = myRole === 'worker'
                    ? (b.user?.full_name || `Customer #${b.user_id}`)
                    : (b.worker?.full_name || `Worker #${b.worker_id}`);
                  return (
                    <TouchableOpacity accessibilityRole="button"
                      key={b.id}
                      style={[styles.bookingChip, active && styles.bookingChipActive]}
                      onPress={() => selectBooking(b)}
                    >
                      <Text style={[styles.bookingChipText, active && { color: '#fff' }]}>
                        #{b.id} • {counterpart}
                      </Text>
                    </TouchableOpacity>
                  );
                })}
              </ScrollView>
            )}

            <View style={styles.infoBox}>
              <Text style={styles.infoLabel}>{ui("Complaint Against:")}</Text>
              <Text style={styles.infoValue}>
                {reportedName || (reportedId ? `${reportedRole} #${reportedId}` : ui("Select a booking above"))}
              </Text>
              <Text style={styles.infoLabel}>{ui("Related Booking ID:")} {selectedBookingId ? `#${selectedBookingId}` : '—'}</Text>
            </View>

            <Text style={styles.label}>{ui("Complaint Category")}</Text>
            <View style={styles.chipsWrap}>
              {categories.map((cat) => {
                const active = category === cat;
                return (
                  <TouchableOpacity accessibilityRole="button"
                    key={displayLabel(cat)}
                    style={[styles.catChip, active && styles.catChipActive]}
                    onPress={() => setCategory(cat)}
                  >
                    <Text style={[styles.catChipText, active && { color: '#fff' }]}>{displayLabel(cat)}</Text>
                  </TouchableOpacity>
                );
              })}
            </View>

            <Text style={styles.label}>{ui("Priority")}</Text>
            <View style={styles.priRow}>
              {(['low', 'medium', 'high'] as const).map((p) => (
                <TouchableOpacity accessibilityRole="button"
                  key={p}
                  style={[styles.priBtn, priority === p && styles.priBtnActive]}
                  onPress={() => setPriority(p)}
                >
                  <Text style={[styles.priText, priority === p && { color: '#fff' }]}>{displayLabel(p.toUpperCase())}</Text>
                </TouchableOpacity>
              ))}
            </View>

            <Text style={styles.label}>{ui("Description")}</Text>
            <TextInput
              style={styles.textArea}
              multiline
              accessibilityLabel={ui("Explain what happened clearly (at least 10 characters)...")} placeholder={ui("Explain what happened clearly (at least 10 characters)...")}
              value={description}
              onChangeText={setDescription}
            />

            <Text style={styles.label}>{ui("Evidence Upload (Optional, up to 5 images)")}</Text>
            <View style={styles.evidenceRow}>
              {evidence.map((e, idx) => (
                <View key={`${e.url}-${idx}`} style={styles.thumbWrap}>
                  <Image source={{ uri: e.preview || e.url }} style={styles.thumb} />
                  <TouchableOpacity accessibilityRole="button"
                    style={styles.removeBtn}
                    onPress={() => setEvidence((prev) => prev.filter((_, i) => i !== idx))}
                  >
                    <Ionicons name="close" size={12} color="#fff" />
                  </TouchableOpacity>
                </View>
              ))}
              {evidence.length < 5 && (
                <TouchableOpacity accessibilityRole="button" style={styles.uploadBtn} onPress={() => void attachEvidence()} disabled={uploading}>
                  {uploading ? <ActivityIndicator color="#6F42C1" /> : <Ionicons name="cloud-upload-outline" size={22} color="#6F42C1" />}
                  <Text style={styles.uploadText}>{ui("Add Photo")}</Text>
                </TouchableOpacity>
              )}
            </View>

            <TouchableOpacity accessibilityRole="button"
              style={[styles.submitBtn, submitting && { opacity: 0.6 }]}
              disabled={submitting}
              onPress={() => void handleSubmit()}
            >
              {submitting ? <ActivityIndicator color="#fff" /> : <Text style={styles.submitText}>{ui("Submit Complaint")}</Text>}
            </TouchableOpacity>
          </ScrollView>
        </KeyboardAvoidingView>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: '#f8f5ff' },
  header: { flexDirection: 'row', alignItems: 'center', gap: 12, paddingHorizontal: 16, paddingTop: 16, paddingBottom: 12, backgroundColor: '#fff' },
  backBtn: { width: 38, height: 38, borderRadius: 19, backgroundColor: '#f0e6ff', alignItems: 'center', justifyContent: 'center' },
  title: { fontSize: 19, fontWeight: '800', color: '#1f2937' },
  tabRow: { flexDirection: 'row', backgroundColor: '#fff', borderBottomWidth: 1, borderBottomColor: '#f3e8ff' },
  tab: { flex: 1, paddingVertical: 12, alignItems: 'center', borderBottomWidth: 2, borderBottomColor: 'transparent' },
  tabActive: { borderBottomColor: '#6F42C1' },
  tabText: { fontSize: 13, fontWeight: '700', color: '#6b7280' },
  tabTextActive: { color: '#6F42C1' },
  card: { backgroundColor: '#fff', borderRadius: 16, padding: 14, marginBottom: 10, borderWidth: 1, borderColor: '#ede9fe' },
  cardHead: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  code: { fontSize: 14, fontWeight: '800', color: '#1f2937' },
  statusBadge: { paddingHorizontal: 10, paddingVertical: 3, borderRadius: 10 },
  statusText: { fontSize: 11, fontWeight: '700' },
  cat: { fontSize: 14, fontWeight: '700', color: '#111827', marginTop: 6 },
  sub: { fontSize: 12, color: '#6b7280', marginTop: 2 },
  desc: { fontSize: 13, color: '#374151', marginTop: 6 },
  date: { fontSize: 11, color: '#9ca3af', marginTop: 6 },
  resBox: { marginTop: 8, backgroundColor: '#f3e8ff', borderRadius: 10, padding: 10 },
  resTitle: { fontSize: 11, fontWeight: '800', color: '#6F42C1' },
  resBody: { fontSize: 12, color: '#1f2937', marginTop: 2 },
  centerBox: { alignItems: 'center', padding: 32 },
  errText: { color: '#dc2626', fontSize: 13, marginBottom: 10 },
  emptyText: { color: '#6b7280', fontSize: 13, marginVertical: 10 },
  retryBtn: { backgroundColor: '#6F42C1', paddingHorizontal: 18, paddingVertical: 10, borderRadius: 12, marginTop: 6 },
  retryText: { color: '#fff', fontWeight: '700' },
  label: { fontSize: 12, fontWeight: '800', color: '#6F42C1', marginTop: 14, marginBottom: 6 },
  helper: { fontSize: 12, color: '#6b7280', fontStyle: 'italic' },
  bookingChip: { paddingHorizontal: 12, paddingVertical: 8, borderRadius: 14, backgroundColor: '#fff', borderWidth: 1, borderColor: '#d8b4fe', marginRight: 8 },
  bookingChipActive: { backgroundColor: '#6F42C1', borderColor: '#6F42C1' },
  bookingChipText: { fontSize: 12, fontWeight: '700', color: '#374151' },
  infoBox: { backgroundColor: '#fff', borderRadius: 12, padding: 12, borderWidth: 1, borderColor: '#ede9fe', gap: 3 },
  infoLabel: { fontSize: 12, color: '#6b7280', fontWeight: '600' },
  infoValue: { fontSize: 14, color: '#1f2937', fontWeight: '800' },
  chipsWrap: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  catChip: { paddingHorizontal: 12, paddingVertical: 7, borderRadius: 14, backgroundColor: '#fff', borderWidth: 1, borderColor: '#e5e7eb' },
  catChipActive: { backgroundColor: '#6F42C1', borderColor: '#6F42C1' },
  catChipText: { fontSize: 12, fontWeight: '600', color: '#374151' },
  priRow: { flexDirection: 'row', gap: 8 },
  priBtn: { flex: 1, paddingVertical: 8, borderRadius: 12, backgroundColor: '#fff', borderWidth: 1, borderColor: '#e5e7eb', alignItems: 'center' },
  priBtnActive: { backgroundColor: '#6F42C1', borderColor: '#6F42C1' },
  priText: { fontSize: 12, fontWeight: '700', color: '#374151' },
  textArea: { backgroundColor: '#fff', borderWidth: 1, borderColor: '#e5e7eb', borderRadius: 12, padding: 12, minHeight: 95, fontSize: 13, color: '#111827', textAlignVertical: 'top' },
  evidenceRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 10 },
  thumbWrap: { position: 'relative' },
  thumb: { width: 70, height: 70, borderRadius: 10, backgroundColor: '#e5e7eb' },
  removeBtn: { position: 'absolute', top: -6, right: -6, width: 20, height: 20, borderRadius: 10, backgroundColor: '#dc2626', alignItems: 'center', justifyContent: 'center' },
  uploadBtn: { width: 76, height: 70, borderRadius: 10, borderWidth: 1.5, borderStyle: 'dashed', borderColor: '#6F42C1', backgroundColor: '#f3e8ff', alignItems: 'center', justifyContent: 'center' },
  uploadText: { fontSize: 10, fontWeight: '700', color: '#6F42C1', marginTop: 2 },
  submitBtn: { backgroundColor: '#6F42C1', paddingVertical: 14, borderRadius: 14, alignItems: 'center', marginTop: 20 },
  submitText: { color: '#fff', fontWeight: '800', fontSize: 15 },
});
