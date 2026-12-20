import { ui, useUiLanguage, displayLabel, localError } from '@/lib/ui';
import { AdminBottomNav, AdminScreenHeader } from '@/components/admin-portal-header';
import { authFetch, expectJson } from '@/lib/api';
import { Ionicons } from '@expo/vector-icons';
import { Stack, useLocalSearchParams } from 'expo-router';
import React, { useEffect, useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  Platform,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';

type TargetAccount = {
  id: number;
  display_id: string;
  role: 'user' | 'worker';
  full_name: string;
  account_status: string;
};

type ActionType = 'warning' | 'suspend' | 'deactivate' | 'block' | 'reinstate';

const ACTIONS: { key: ActionType; label: string; color: string; icon: React.ComponentProps<typeof Ionicons>['name'] }[] = [
  { key: 'warning', label: "Issue Warning", color: '#d97706', icon: 'warning-outline' },
  { key: 'suspend', label: "Temporary Suspension", color: '#ea580c', icon: 'pause-circle-outline' },
  { key: 'deactivate', label: "Deactivate Account", color: '#4b5563', icon: 'power-outline' },
  { key: 'block', label: "Permanently Block", color: '#dc2626', icon: 'ban-outline' },
  { key: 'reinstate', label: "Reinstate Account", color: '#10b981', icon: 'checkmark-circle-outline' },
];

export default function AdminModerationScreen() {
  useUiLanguage();
  const params = useLocalSearchParams<{ targetId?: string; targetRole?: string; targetName?: string; complaintId?: string }>();
  const [searchQ, setSearchQ] = useState('');
  const [searchResults, setSearchResults] = useState<TargetAccount[]>([]);
  const [target, setTarget] = useState<TargetAccount | null>(null);
  const [actionType, setActionType] = useState<ActionType>('warning');
  const [reason, setReason] = useState('');
  const [durationDays, setDurationDays] = useState('7');
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (params.targetId && (params.targetRole === 'user' || params.targetRole === 'worker')) {
      const idNum = Number(params.targetId);
      if (idNum > 0) {
        const prefix = params.targetRole === 'worker' ? 'WKR' : 'CUS';
        setTarget({
          id: idNum,
          display_id: `${prefix}${String(idNum).padStart(3, '0')}`,
          role: params.targetRole,
          full_name: params.targetName || `${prefix}${idNum}`,
          account_status: 'active',
        });
      }
    }
  }, [params.targetId, params.targetRole, params.targetName]);

  useEffect(() => {
    if (!searchQ.trim()) {
      setSearchResults([]);
      return;
    }
    const timer = setTimeout(async () => {
      try {
        const data = await expectJson<{ items: TargetAccount[] }>(
          await authFetch(`/admin/users/search?q=${encodeURIComponent(searchQ.trim())}&limit=8`),
          'Search failed',
        );
        setSearchResults(data.items || []);
      } catch {}
    }, 250);
    return () => clearTimeout(timer);
  }, [searchQ]);

  const executeAction = async () => {
    if (!target) return Alert.alert(ui("Select user"), ui("Choose a customer or worker first."));
    if (reason.trim().length < 5) return Alert.alert(ui("Reason required"), ui("Provide a reason (at least 5 characters)."));
    let daysNum: number | undefined;
    if (actionType === 'suspend') {
      daysNum = Number(durationDays);
      if (!Number.isInteger(daysNum) || daysNum < 1 || daysNum > 365) {
        return Alert.alert(ui("Invalid duration"), ui('Enter suspension duration between 1 and 365 days.'));
      }
    }

    const doRun = async () => {
      setSubmitting(true);
      try {
        const res = await expectJson<{ account_status: string }>(
          await authFetch('/admin/moderation', {
            method: 'POST',
            json: {
              target_id: target.id,
              target_role: target.role,
              action_type: actionType,
              reason: reason.trim(),
              duration_days: daysNum,
              complaint_id: params.complaintId ? Number(params.complaintId) : undefined,
            },
          }),
          'Could not execute moderation action',
        );
        setTarget((t) => (t ? { ...t, account_status: res.account_status } : t));
        setReason('');
        Alert.alert(ui('Action Recorded'), ui("Account status is now '{status}' and logged in Audit Logs.", { status: displayLabel(res.account_status) }));
      } catch (e: any) {
        Alert.alert(ui('Moderation Failed'), localError(e?.message || 'Could not apply moderation action'));
      } finally {
        setSubmitting(false);
      }
    };

    const msg = ui("Apply \"{action}\" to {name} ({id})?", { action: displayLabel(actionType), name: target.full_name, id: target.display_id });
    if (Platform.OS === 'web') {
      if (typeof window === 'undefined' || window.confirm(msg)) await doRun();
      return;
    }
    Alert.alert(ui('Confirm Moderation Action'), msg, [
      { text: ui("Cancel"), style: 'cancel' },
      { text: ui("Confirm"), style: 'destructive', onPress: () => { void doRun(); } },
    ]);
  };

  return (
    <View style={styles.screen}>
      <Stack.Screen options={{ headerShown: false }} />
      <AdminScreenHeader title={ui("User Moderation")} subtitle={ui("Audited account warnings, suspensions & blocks")} />

      <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 16, paddingBottom: 80 }} keyboardShouldPersistTaps="handled">
        <Text style={styles.label}>{ui("Target Account")}</Text>
        {target ? (
          <View style={styles.targetCard}>
            <View style={{ flex: 1 }}>
              <Text style={styles.targetName}>{target.full_name} ({target.display_id})</Text>
              <Text style={styles.targetSub}>{ui("Role:")} {displayLabel(target.role)} {ui("• Status:")} {displayLabel(target.account_status)}</Text>
            </View>
            <TouchableOpacity accessibilityRole="button" onPress={() => setTarget(null)}>
              <Text style={styles.changeLink}>{ui("Change")}</Text>
            </TouchableOpacity>
          </View>
        ) : (
          <View style={styles.searchWrap}>
            <TextInput
              style={styles.input}
              accessibilityLabel={ui("Search user/worker by name, mobile or ID...")} placeholder={ui("Search user/worker by name, mobile or ID...")}
              value={searchQ}
              onChangeText={setSearchQ}
            />
            {searchResults.map((u) => (
              <TouchableOpacity accessibilityRole="button"
                key={`${u.role}-${u.id}`}
                style={styles.pickRow}
                onPress={() => { setTarget(u); setSearchQ(''); setSearchResults([]); }}
              >
                <Text style={styles.pickName}>{u.full_name} ({u.display_id})</Text>
                <Text style={styles.pickMeta}>{displayLabel(u.role)} • {displayLabel(u.account_status)}</Text>
              </TouchableOpacity>
            ))}
          </View>
        )}

        <Text style={styles.label}>{ui("Moderation Action")}</Text>
        <View style={styles.actionList}>
          {ACTIONS.map((a) => {
            const active = actionType === a.key;
            return (
              <TouchableOpacity accessibilityRole="button"
                key={a.key}
                style={[styles.actionCard, active && { borderColor: a.color, backgroundColor: '#fff' }]}
                onPress={() => setActionType(a.key)}
              >
                <Ionicons name={a.icon} size={18} color={a.color} />
                <Text style={[styles.actionLabel, active && { color: a.color, fontWeight: '800' }]}>{ui(a.label)}</Text>
                {active ? <Ionicons name="checkmark-circle" size={18} color={a.color} /> : null}
              </TouchableOpacity>
            );
          })}
        </View>

        {actionType === 'suspend' && (
          <>
            <Text style={styles.label}>{ui("Suspension Duration (Days)")}</Text>
            <TextInput
              style={styles.input}
              keyboardType="numeric"
              accessibilityLabel={ui("e.g. 7")} placeholder={ui("e.g. 7")}
              value={durationDays}
              onChangeText={setDurationDays}
            />
          </>
        )}

        <Text style={styles.label}>{ui("Reason (Required)")}</Text>
        <TextInput
          style={[styles.input, { minHeight: 85, textAlignVertical: 'top' }]}
          multiline
          accessibilityLabel={ui("Document the policy reason for this moderation decision...")} placeholder={ui("Document the policy reason for this moderation decision...")}
          value={reason}
          onChangeText={setReason}
        />

        <TouchableOpacity accessibilityRole="button"
          style={[styles.submitBtn, submitting && { opacity: 0.6 }]}
          disabled={submitting}
          onPress={() => void executeAction()}
        >
          {submitting ? <ActivityIndicator color="#fff" /> : <Text style={styles.submitText}>{ui("Execute Moderation Action")}</Text>}
        </TouchableOpacity>
      </ScrollView>
      <AdminBottomNav currentTab="moderation" />
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: '#f8f5ff' },
  label: { fontSize: 12, fontWeight: '800', color: '#6F42C1', marginTop: 14, marginBottom: 6 },
  targetCard: {
    flexDirection: 'row', alignItems: 'center', backgroundColor: '#fff',
    borderRadius: 14, padding: 14, borderWidth: 1, borderColor: '#d8b4fe',
  },
  targetName: { fontSize: 15, fontWeight: '800', color: '#1f2937' },
  targetSub: { fontSize: 12, color: '#6b7280', marginTop: 2 },
  changeLink: { color: '#6F42C1', fontWeight: '700', fontSize: 13 },
  searchWrap: { backgroundColor: '#fff', borderRadius: 14, padding: 10, borderWidth: 1, borderColor: '#ede9fe' },
  input: {
    backgroundColor: '#fff', borderWidth: 1, borderColor: '#e5e7eb',
    borderRadius: 12, paddingHorizontal: 12, paddingVertical: 10, fontSize: 14, color: '#111827',
  },
  pickRow: { paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: '#f3f4f6' },
  pickName: { fontSize: 13, fontWeight: '700', color: '#1f2937' },
  pickMeta: { fontSize: 11, color: '#6b7280' },
  actionList: { gap: 8 },
  actionCard: {
    flexDirection: 'row', alignItems: 'center', gap: 10, backgroundColor: '#fafafa',
    borderRadius: 12, padding: 12, borderWidth: 1.5, borderColor: '#ede9fe',
  },
  actionLabel: { flex: 1, fontSize: 14, fontWeight: '600', color: '#374151' },
  submitBtn: { backgroundColor: '#6F42C1', paddingVertical: 14, borderRadius: 14, alignItems: 'center', marginTop: 18 },
  submitText: { color: '#fff', fontWeight: '800', fontSize: 15 },
});
