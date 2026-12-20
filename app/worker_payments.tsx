import { Listen } from '@/components/access';
import { ui, useUiLanguage, localError } from '@/lib/ui';
import BottomNav from '@/components/bottom-nav';
import { authFetch, expectJson, getAuth } from '@/lib/api';
import { platformShadow } from '@/lib/shadow';
import { Ionicons } from '@expo/vector-icons';
import { Stack, useFocusEffect } from 'expo-router';
import React, { useCallback, useState } from 'react';
import {
    ActivityIndicator,
    Alert,
    Image,
    KeyboardAvoidingView,
    Modal,
    ScrollView,
    StyleSheet,
    Text,
    TextInput,
    TouchableOpacity,
    View,
} from 'react-native';

type PaymentHistoryItem = {
  id: number;
  booking_id: number | null;
  booking_status?: string | null;
  amount: number;
  payment_status: string;
  payment_method: string | null;
  razorpay_payment_id?: string | null;
  paid_at: string | null;
  created_at: string;
  payment_proof_image: string | null;
  client_name?: string;
};

type EarningsSummary = {
  total_received: number;
  completed_earnings: number;
  pending_earnings: number;
  withdrawn_amount: number;
  pending_withdrawals: number;
  available_balance: number;
  total_payments_count: number;
  payments: PaymentHistoryItem[];
};

type WithdrawalItem = {
  id: number;
  amount: number;
  status: 'pending' | 'success' | 'failed';
  admin_note?: string | null;
  requested_at: string | null;
  processed_at: string | null;
};

type BankAccount = {
  bank_name?: string | null;
  account_number_masked?: string | null;
  has_account_number?: boolean;
  ifsc_code?: string | null;
  upi_id?: string | null;
  account_holder_name?: string | null;
};

type BankDetails = {
  bank_name: string;
  account_number_masked: string;
  has_account_number: boolean;
  ifsc_code: string;
  upi_id: string;
  account_holder_name: string;
};

type BankForm = {
  bank_name: string;
  account_number: string;
  ifsc_code: string;
  upi_id: string;
  account_holder_name: string;
  current_password: string;
};

const EMPTY_BANK: BankDetails = {
  bank_name: '', account_number_masked: '', has_account_number: false, ifsc_code: '', upi_id: '', account_holder_name: '',
};

const EMPTY_BANK_FORM: BankForm = {
  bank_name: '', account_number: '', ifsc_code: '', upi_id: '', account_holder_name: '', current_password: '',
};

function firstProofUrl(raw?: string | null): string | null {
  if (!raw) return null;
  const s = raw.trim();
  if (s.startsWith('[')) {
    try {
      const arr = JSON.parse(s);
      if (Array.isArray(arr) && arr.length > 0) return String(arr[0]);
    } catch {}
  }
  return s || null;
}

export default function WorkerPaymentsPage() {
  const {lang} = useUiLanguage();
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [history, setHistory] = useState<PaymentHistoryItem[]>([]);
  const [withdrawHistory, setWithdrawHistory] = useState<WithdrawalItem[]>([]);
  const [summary, setSummary] = useState<Omit<EarningsSummary, 'payments'>>({
    total_received: 0,
    completed_earnings: 0,
    pending_earnings: 0,
    withdrawn_amount: 0,
    pending_withdrawals: 0,
    available_balance: 0,
    total_payments_count: 0,
  });
  const [showWithdrawModal, setShowWithdrawModal] = useState(false);
  const [withdrawAmount, setWithdrawAmount] = useState('');
  const [bankDetails, setBankDetails] = useState<BankDetails>(EMPTY_BANK);
  const [editingBank, setEditingBank] = useState(false);
  const [bankForm, setBankForm] = useState<BankForm>(EMPTY_BANK_FORM);
  const [savingBank, setSavingBank] = useState(false);
  const [viewImage, setViewImage] = useState<string | null>(null);
  const [historyTab, setHistoryTab] = useState<'received' | 'withdraw'>('received');

  const totalReceived = summary.total_received;
  const totalWithdrawn = summary.withdrawn_amount;
  const balance = summary.available_balance;
  const hasPayoutMethod = Boolean(
    (bankDetails.has_account_number && bankDetails.ifsc_code) || bankDetails.upi_id,
  );

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    let wid = 0;
    try {
      const auth = await getAuth();
      if (auth?.id) wid = Number(auth.id);
    } catch {}
    if (!wid) { setLoading(false); return; }

    try {
      const data = await expectJson<EarningsSummary>(
        await authFetch('/payments/worker/summary?limit=100'),
        'Could not load earnings summary',
      );
      setSummary({
        total_received: Number(data.total_received || 0),
        completed_earnings: Number(data.completed_earnings || 0),
        pending_earnings: Number(data.pending_earnings || 0),
        withdrawn_amount: Number(data.withdrawn_amount || 0),
        pending_withdrawals: Number(data.pending_withdrawals || 0),
        available_balance: Number(data.available_balance || 0),
        total_payments_count: Number(data.total_payments_count || 0),
      });
      setHistory(Array.isArray(data.payments) ? data.payments : []);
    } catch (e: any) {
      setLoadError(e?.message || 'Could not load payment summary');
    }

    try {
      const baRes = await authFetch('/payments/bank-account');
      if (baRes.ok) {
        const ba: BankAccount | null = await baRes.json();
        if (ba) {
          setBankDetails({
            bank_name: ba.bank_name || '',
            account_number_masked: ba.account_number_masked || '',
            has_account_number: Boolean(ba.has_account_number),
            ifsc_code: ba.ifsc_code || '',
            upi_id: ba.upi_id || '',
            account_holder_name: ba.account_holder_name || '',
          });
        }
      }
    } catch (e) {
      console.warn('Failed to load bank details', e);
    }

    try {
      const wRes = await authFetch('/payments/withdraw/history');
      if (wRes.ok) {
        const wData: WithdrawalItem[] = await wRes.json();
        setWithdrawHistory(Array.isArray(wData) ? wData : []);
      }
    } catch (e) {
      console.warn('Failed to load withdrawal history', e);
    }

    setLoading(false);
  }, []);

  useFocusEffect(
    useCallback(() => {
      void load();
    }, [load]),
  );

  async function handleWithdraw() {
    const amt = Number(withdrawAmount);
    if (!amt || amt <= 0) {
      Alert.alert(ui("Invalid amount"), ui("Enter a positive amount to withdraw."));
      return;
    }
    if (amt > balance) {
      Alert.alert(ui("Insufficient balance"), ui("You have {amount} available. Please enter a lower amount.", { amount: fmt(balance) }));
      return;
    }
    try {
      const res = await authFetch('/payments/withdraw', {
        method: 'POST',
        json: { amount: amt },
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.detail || 'Withdrawal request failed');
      }
      setShowWithdrawModal(false);
      setWithdrawAmount('');
      await load();
      Alert.alert(
        ui("Withdrawal requested"),
        ui("₹{amount} has been queued for manual payout processing to your registered account.", { amount: amt.toFixed(2) }),
      );
    } catch (e: any) {
      Alert.alert(ui("Error"), localError(e?.message || 'Could not submit withdrawal request.'));
    }
  }

  async function saveBankDetails() {
    if (!bankForm.current_password.trim()) {
      Alert.alert(ui("Password required"), ui("Enter your current password to update payout details."));
      return;
    }
    setSavingBank(true);
    try {
      const payload: Record<string, string> = {
        bank_name: bankForm.bank_name,
        ifsc_code: bankForm.ifsc_code,
        upi_id: bankForm.upi_id,
        account_holder_name: bankForm.account_holder_name,
        current_password: bankForm.current_password,
      };
      // Only send account_number when the worker enters a new full value.
      if (bankForm.account_number.trim()) {
        payload.account_number = bankForm.account_number.trim();
      }
      const res = await authFetch('/payments/bank-account', {
        method: 'PUT',
        json: payload,
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(typeof data.detail === 'string' ? data.detail : 'Could not save bank details');
      }
      const saved: BankAccount = await res.json();
      setBankDetails({
        bank_name: saved.bank_name || '',
        account_number_masked: saved.account_number_masked || '',
        has_account_number: Boolean(saved.has_account_number),
        ifsc_code: saved.ifsc_code || '',
        upi_id: saved.upi_id || '',
        account_holder_name: saved.account_holder_name || '',
      });
      setBankForm(EMPTY_BANK_FORM);
      setEditingBank(false);
      Alert.alert(ui("Saved"), ui("Your payout details have been encrypted and saved."));
    } catch (e: any) {
      Alert.alert(ui("Error"), localError(e?.message || 'Could not save bank details. Please try again.'));
    } finally {
      setSavingBank(false);
    }
  }

  const fmt = (n: number) => `₹${n.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

  if (loading) {
    return (
      <View style={styles.screen}>
        <Stack.Screen options={{ headerShown: false }} />
        <View style={styles.centered}><ActivityIndicator size="large" color="#6F42C1" /></View>
        <BottomNav currentRoute="payments" role="worker" />
      </View>
    );
  }

  return (
    <View style={styles.screen}>
      <Stack.Screen options={{ title: 'Payments', headerShown: false }} />
      <ScrollView contentContainerStyle={{ paddingBottom: 100 }} showsVerticalScrollIndicator={false}>
        <View style={styles.frame}>
          <Text style={styles.pageTitle}>{ui("Payments")}</Text>

          {loadError ? (
            <TouchableOpacity accessibilityRole="button" style={styles.section} onPress={() => void load()}>
              <Text style={{ color: '#991b1b', fontWeight: '700' }}>{localError(loadError)} {ui("— tap to retry")}</Text>
            </TouchableOpacity>
          ) : null}

          {/* Summary cards */}
          <View style={styles.cardsRow}>
            <View style={[styles.summaryCard, styles.receivedCard]}>
              <Text style={styles.cardLabel}>{ui("Total Received")}</Text>
          <Listen text={ui("Received ₹{amount}", {amount: totalReceived})} />
              <Text style={styles.cardAmount}>{fmt(totalReceived)}</Text>
            </View>
            <View style={[styles.summaryCard, styles.receivedCard]}>
              <Text style={styles.cardLabel}>{ui("Completed")}</Text>
              <Text style={styles.cardAmount}>{fmt(summary.completed_earnings)}</Text>
            </View>
          </View>
          <View style={styles.cardsRow}>
            <View style={[styles.summaryCard, styles.withdrawnCard]}>
              <Text style={styles.cardLabel}>{ui("Withdrawn")}</Text>
              <Text style={[styles.cardAmount, { color: '#991b1b' }]}>{fmt(totalWithdrawn)}</Text>
            </View>
            <View style={[styles.summaryCard, styles.withdrawnCard]}>
              <Text style={styles.cardLabel}>{ui("Pending Payout")}</Text>
              <Text style={[styles.cardAmount, { color: '#92400e' }]}>{fmt(summary.pending_withdrawals)}</Text>
            </View>
          </View>

          <View style={[styles.summaryCard, styles.balanceCard]}>
            <View style={styles.balanceRow}>
              <Text style={styles.balanceLabel}>{ui("Available Balance")}</Text>
              <Text style={styles.balanceAmount}>{fmt(balance)}</Text>
            </View>
            <TouchableOpacity accessibilityRole="button"
              style={[styles.withdrawBtn, (balance <= 0 || !hasPayoutMethod) && styles.withdrawBtnDisabled]}
              disabled={balance <= 0 || !hasPayoutMethod}
              onPress={() => {
                if (!hasPayoutMethod) {
                  Alert.alert(
                    ui("Payout details required"),
                    ui("Please add a bank account (with IFSC) or a UPI ID before requesting a withdrawal."),
                    [
                      { text: ui("Cancel"), style: 'cancel' },
                      { text: ui("Add Details"), onPress: () => setEditingBank(true) },
                    ],
                  );
                  return;
                }
                setShowWithdrawModal(true);
              }}
            >
              <Ionicons name="wallet-outline" size={16} color="#fff" />
              <Text style={styles.withdrawBtnText}>{ui("Withdraw")}</Text>
            </TouchableOpacity>
          </View>

          {/* Bank details */}
          <View style={styles.section}>
            <View style={styles.sectionHead}>
              <Text style={styles.sectionTitle}>{ui("Bank / UPI Details")}</Text>
              <TouchableOpacity accessibilityRole="button"
                onPress={() => {
                  if (!editingBank) {
                    setBankForm({
                      bank_name: bankDetails.bank_name,
                      account_number: '',
                      ifsc_code: bankDetails.ifsc_code,
                      upi_id: bankDetails.upi_id,
                      account_holder_name: bankDetails.account_holder_name,
                      current_password: '',
                    });
                  }
                  setEditingBank((prev) => !prev);
                }}
              >
                <Text style={styles.editLink}>{editingBank ? ui("Cancel") : ui("Edit")}</Text>
              </TouchableOpacity>
            </View>

            {editingBank ? (
              <View style={styles.bankForm}>
                <View style={styles.fieldRow}>
                  <Text style={styles.fieldLabel}>{ui("Account Holder Name")}</Text>
                  <TextInput
                    style={styles.fieldInput}
                    value={bankForm.account_holder_name}
                    onChangeText={(v) => setBankForm((f) => ({ ...f, account_holder_name: v }))}
                    placeholder={ui("As per bank records")}
                    placeholderTextColor="#aaa"
                    autoCapitalize="words"
                  />
                </View>
                <View style={styles.fieldRow}>
                  <Text style={styles.fieldLabel}>{ui("Bank Name")}</Text>
                  <TextInput
                    style={styles.fieldInput}
                    value={bankForm.bank_name}
                    onChangeText={(v) => setBankForm((f) => ({ ...f, bank_name: v }))}
                    placeholder={ui("e.g. HDFC Bank")}
                    placeholderTextColor="#aaa"
                  />
                </View>
                <View style={styles.fieldRow}>
                  <Text style={styles.fieldLabel}>{ui("Account Number")}</Text>
                  <TextInput
                    style={styles.fieldInput}
                    value={bankForm.account_number}
                    onChangeText={(v) => setBankForm((f) => ({ ...f, account_number: v }))}
                    placeholder={ui("Your account number")}
                    placeholderTextColor="#aaa"
                    keyboardType="numeric"
                  />
                </View>
                <View style={styles.fieldRow}>
                  <Text style={styles.fieldLabel}>{ui("IFSC Code")}</Text>
                  <TextInput
                    style={styles.fieldInput}
                    value={bankForm.ifsc_code}
                    onChangeText={(v) => setBankForm((f) => ({ ...f, ifsc_code: v }))}
                    placeholder={ui("e.g. HDFC0001234")}
                    placeholderTextColor="#aaa"
                    autoCapitalize="characters"
                  />
                </View>
                <View style={styles.fieldRow}>
                  <Text style={styles.fieldLabel}>{ui("UPI ID (optional)")}</Text>
                  <TextInput
                    style={styles.fieldInput}
                    value={bankForm.upi_id}
                    onChangeText={(v) => setBankForm((f) => ({ ...f, upi_id: v }))}
                    placeholder={ui("e.g. yourname@upi")}
                    placeholderTextColor="#aaa"
                    keyboardType="email-address"
                  />
                </View>
                <View style={styles.fieldRow}>
                  <Text style={styles.fieldLabel}>{ui("Current Password (required to update)")}</Text>
                  <TextInput
                    style={styles.fieldInput}
                    value={bankForm.current_password}
                    onChangeText={(v) => setBankForm((f) => ({ ...f, current_password: v }))}
                    placeholder={ui("Re-enter your account password")}
                    placeholderTextColor="#aaa"
                    secureTextEntry
                  />
                </View>
                <TouchableOpacity accessibilityRole="button"
                  style={styles.saveBankBtn}
                  disabled={savingBank}
                  onPress={() => void saveBankDetails()}
                >
                  {savingBank
                    ? <ActivityIndicator size="small" color="#fff" />
                    : <Text style={styles.saveBankText}>{ui("Save Details")}</Text>}
                </TouchableOpacity>
              </View>
            ) : hasPayoutMethod ? (
              <View style={styles.bankDisplay}>
                {bankDetails.account_holder_name ? (
                  <View style={styles.bankRow}><Text style={styles.bankKey}>{ui("Name")}</Text><Text style={styles.bankVal}>{bankDetails.account_holder_name}</Text></View>
                ) : null}
                {bankDetails.bank_name ? (
                  <View style={styles.bankRow}><Text style={styles.bankKey}>{ui("Bank")}</Text><Text style={styles.bankVal}>{bankDetails.bank_name}</Text></View>
                ) : null}
                {bankDetails.account_number_masked ? (
                  <View style={styles.bankRow}><Text style={styles.bankKey}>{ui("A/C")}</Text><Text style={styles.bankVal}>{bankDetails.account_number_masked}</Text></View>
                ) : null}
                {bankDetails.ifsc_code ? (
                  <View style={styles.bankRow}><Text style={styles.bankKey}>IFSC</Text><Text style={styles.bankVal}>{bankDetails.ifsc_code}</Text></View>
                ) : null}
                {bankDetails.upi_id ? (
                  <View style={styles.bankRow}><Text style={styles.bankKey}>UPI</Text><Text style={styles.bankVal}>{bankDetails.upi_id}</Text></View>
                ) : null}
              </View>
            ) : (
              <TouchableOpacity accessibilityRole="button" style={styles.addBankBtn} onPress={() => setEditingBank(true)}>
                <Ionicons name="add-circle-outline" size={18} color="#6F42C1" />
                <Text style={styles.addBankText}>{ui("Add bank account or UPI")}</Text>
              </TouchableOpacity>
            )}
          </View>

          {/* History — Received / Withdraw tabs */}
          <View style={styles.section}>
            <Text style={styles.sectionTitle}>{ui("History")}</Text>
            <View style={styles.historyTabRow}>
              <TouchableOpacity accessibilityRole="button"
                style={[styles.historyTabBtn, historyTab === 'received' && styles.historyTabBtnActive]}
                onPress={() => setHistoryTab('received')}
              >
                <Text style={[styles.historyTabText, historyTab === 'received' && styles.historyTabTextActive]}>{ui("Received (")}{history.length})
                </Text>
              </TouchableOpacity>
              <TouchableOpacity accessibilityRole="button"
                style={[styles.historyTabBtn, historyTab === 'withdraw' && styles.historyTabBtnActive]}
                onPress={() => setHistoryTab('withdraw')}
              >
                <Text style={[styles.historyTabText, historyTab === 'withdraw' && styles.historyTabTextActive]}>{ui("Withdraw (")}{withdrawHistory.length})
                </Text>
              </TouchableOpacity>
            </View>

            {historyTab === 'received' ? (
              history.length === 0 ? (
                <Text style={styles.emptyText}>{ui("No payments received yet.")}</Text>
              ) : (
                history.map((item) => (
                  <View key={item.id} style={styles.historyItem}>
                    <View style={styles.historyLeft}>
                      <Text style={styles.historyClient}>{item.client_name}</Text>
                      <Text style={styles.historyDate}>
                        {item.paid_at ? new Date(item.paid_at).toLocaleDateString(lang + '-IN') : new Date(item.created_at).toLocaleDateString(lang + '-IN')}
                      </Text>
                      <Text style={styles.historyMethod}>
                        {item.payment_method === 'razorpay' ? 'Razorpay' : item.payment_method || ui("Online")}
                        {item.payment_proof_image ? ui(" · Proof uploaded") : ''}
                      </Text>
                      {/* Client's optional payment receipt — tap the thumbnail for the full image. */}
                      {(() => {
                        const proofUrl = firstProofUrl(item.payment_proof_image);
                        if (!proofUrl) return null;
                        return (
                          <TouchableOpacity accessibilityRole="button"
                            style={styles.proofRow}
                            activeOpacity={0.8}
                            onPress={() => setViewImage(proofUrl)}
                          >
                            <Image source={{ uri: proofUrl }} style={styles.proofThumb} />
                            <Text style={styles.proofLink}>
                              <Ionicons name="expand-outline" size={11} color="#6F42C1" /> {ui("Tap to view full receipt")}</Text>
                          </TouchableOpacity>
                        );
                      })()}
                    </View>
                    <View style={styles.historyRight}>
                      <Text style={styles.historyAmount}>+{fmt(item.amount)}</Text>
                      <View style={styles.paidBadge}><Text style={styles.paidBadgeText}>{ui("Paid")}</Text></View>
                    </View>
                  </View>
                ))
              )
            ) : (
              withdrawHistory.length === 0 ? (
                <Text style={styles.emptyText}>{ui("No withdrawal requests yet.")}</Text>
              ) : (
                withdrawHistory.map((item) => (
                  <View key={item.id} style={styles.historyItem}>
                    <View style={styles.historyLeft}>
                      <Text style={styles.historyClient}>{ui("Withdrawal")}</Text>
                      <Text style={styles.historyDate}>
                        {item.requested_at ? new Date(item.requested_at).toLocaleDateString(lang + '-IN') : ''}
                      </Text>
                      <Text style={styles.historyMethod}>
                        {item.status === 'pending' ? ui("⏳ Awaiting processing") :
                         item.status === 'failed' ? `❌ ${ui('Failed')}${item.admin_note ? `: ${item.admin_note}` : ''}` :
                         item.admin_note || ui("Disbursed")}
                      </Text>
                    </View>
                    <View style={styles.historyRight}>
                      <Text style={[styles.historyAmount, { color: '#b91c1c' }]}>-{fmt(item.amount)}</Text>
                      <View style={[
                        styles.paidBadge,
                        item.status === 'pending' && { backgroundColor: '#fee2e2' },
                        item.status === 'success' && { backgroundColor: '#dcfce7' },
                        item.status === 'failed' && { backgroundColor: '#fee2e2' },
                      ]}>
                        <Text style={[
                          styles.paidBadgeText,
                          item.status === 'pending' && { color: '#991b1b' },
                          item.status === 'success' && { color: '#166534' },
                          item.status === 'failed' && { color: '#991b1b' },
                        ]}>
                          {item.status === 'pending' ? ui("Pending") : item.status === 'success' ? ui("Success") : ui("Failed")}
                        </Text>
                      </View>
                    </View>
                  </View>
                ))
              )
            )}
          </View>
        </View>
      </ScrollView>

      {/* Withdraw modal */}
      <Modal visible={showWithdrawModal} transparent animationType="fade" onRequestClose={() => setShowWithdrawModal(false)}>
        <View style={styles.modalOverlay}>
          {/* Inside a Modal the window pans (same as ai-assistant) — 'padding' lifts the card exactly above the keyboard. */}
          <KeyboardAvoidingView behavior="padding" style={{ width: '100%', maxWidth: 340, justifyContent: 'center' }}>
            <View style={styles.modalCard}>
              <Text style={styles.modalTitle}>{ui("Withdraw Funds")}</Text>
              <Text style={styles.modalSub}>{ui("Available balance:")} {fmt(balance)}
                {'\n'}
                {bankDetails.upi_id
                  ? `UPI: ${bankDetails.upi_id}`
                  : `A/c: ${bankDetails.account_number_masked} · ${bankDetails.ifsc_code}`}
              </Text>
              <View style={styles.amountRow}>
                <Text style={styles.rupee}>₹</Text>
                <TextInput
                  style={styles.amountInput}
                  keyboardType="numeric"
                  accessibilityLabel="0" placeholder="0"
                  placeholderTextColor="#bbb"
                  value={withdrawAmount}
                  onChangeText={setWithdrawAmount}
                  autoFocus
                />
              </View>
              <View style={styles.modalActions}>
                <TouchableOpacity accessibilityRole="button" style={[styles.modalBtn, styles.modalCancel]} onPress={() => setShowWithdrawModal(false)}>
                  <Text style={styles.modalCancelText}>{ui("Cancel")}</Text>
                </TouchableOpacity>
                <TouchableOpacity accessibilityRole="button" style={[styles.modalBtn, styles.modalConfirm]} onPress={() => void handleWithdraw()}>
                  <Text style={styles.modalConfirmText}>{ui("Request")}</Text>
                </TouchableOpacity>
              </View>
            </View>
          </KeyboardAvoidingView>
        </View>
      </Modal>

      {/* Full-screen image viewer */}
      <Modal visible={!!viewImage} transparent animationType="fade" onRequestClose={() => setViewImage(null)}>
        <TouchableOpacity accessibilityRole="button" style={styles.imageModalBackdrop} activeOpacity={1} onPress={() => setViewImage(null)}>
          {viewImage ? <Image source={{ uri: viewImage }} style={styles.imageModalImg} resizeMode="contain" /> : null}
          <View style={styles.imageModalCloseRow}>
            <TouchableOpacity accessibilityRole="button" style={styles.imageModalClose} onPress={() => setViewImage(null)}>
              <Ionicons name="close" size={22} color="#fff" />
            </TouchableOpacity>
          </View>
        </TouchableOpacity>
      </Modal>

      <BottomNav currentRoute="payments" role="worker" />
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: '#f8f7fc' },
  frame: { flex: 1, paddingHorizontal: 16, paddingTop: 16 },
  centered: { flex: 1, justifyContent: 'center', alignItems: 'center' },
  pageTitle: { fontSize: 22, fontWeight: '800', color: '#333', marginBottom: 16, textAlign: 'center' },

  cardsRow: { flexDirection: 'row', gap: 10, marginBottom: 10 },
  summaryCard: { flex: 1, borderRadius: 14, padding: 14, ...platformShadow('0px 2px 8px rgba(0,0,0,0.08)', '#000', 0, 2, 0.08, 4, 2) },
  receivedCard: { backgroundColor: '#dcfce7' },
  withdrawnCard: { backgroundColor: '#fff1f2' },
  balanceCard: { backgroundColor: '#fff', borderWidth: 1.5, borderColor: '#6F42C1' },
  cardLabel: { fontSize: 11, fontWeight: '700', color: '#555', marginBottom: 4, textTransform: 'uppercase', letterSpacing: 0.5 },
  cardAmount: { fontSize: 18, fontWeight: '800', color: '#166534' },
  balanceRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 },
  balanceLabel: { fontSize: 14, fontWeight: '700', color: '#333' },
  balanceAmount: { fontSize: 20, fontWeight: '800', color: '#6F42C1' },
  withdrawBtn: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', backgroundColor: '#6F42C1', borderRadius: 10, paddingVertical: 10, gap: 6 },
  withdrawBtnDisabled: { backgroundColor: '#ccc' },
  withdrawBtnText: { color: '#fff', fontWeight: '800', fontSize: 14 },

  section: { backgroundColor: '#fff', borderRadius: 14, padding: 14, marginTop: 12, ...platformShadow('0px 1px 4px rgba(0,0,0,0.06)', '#000', 0, 1, 0.06, 2, 1) },
  sectionHead: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 },
  sectionTitle: { fontSize: 15, fontWeight: '800', color: '#333' },
  editLink: { fontSize: 13, fontWeight: '700', color: '#6F42C1' },

  bankForm: { gap: 10 },
  fieldRow: { gap: 4 },
  fieldLabel: { fontSize: 12, fontWeight: '700', color: '#555' },
  fieldInput: { backgroundColor: '#f8f8f8', borderRadius: 10, paddingHorizontal: 12, paddingVertical: 10, fontSize: 14, color: '#333', borderWidth: 1, borderColor: '#eee' },
  saveBankBtn: { backgroundColor: '#6F42C1', borderRadius: 10, paddingVertical: 12, alignItems: 'center', marginTop: 4 },
  saveBankText: { color: '#fff', fontWeight: '800', fontSize: 14 },

  bankDisplay: { gap: 6 },
  bankRow: { flexDirection: 'row', gap: 8 },
  bankKey: { fontSize: 12, fontWeight: '700', color: '#888', width: 50 },
  bankVal: { fontSize: 13, color: '#333', fontWeight: '600', flex: 1 },

  addBankBtn: { flexDirection: 'row', alignItems: 'center', gap: 6, paddingVertical: 8 },
  addBankText: { fontSize: 13, fontWeight: '700', color: '#6F42C1' },

  historyItem: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', paddingVertical: 12, borderBottomWidth: 1, borderBottomColor: '#f0f0f0' },
  historyLeft: { flex: 1 },
  historyClient: { fontSize: 14, fontWeight: '700', color: '#333' },
  historyDate: { fontSize: 12, color: '#888', marginTop: 2 },
  historyMethod: { fontSize: 11, color: '#aaa', marginTop: 2 },
  historyRight: { alignItems: 'flex-end', gap: 4 },
  historyAmount: { fontSize: 15, fontWeight: '800', color: '#166534' },
  paidBadge: { backgroundColor: '#dcfce7', borderRadius: 6, paddingHorizontal: 8, paddingVertical: 2 },
  paidBadgeText: { fontSize: 10, fontWeight: '800', color: '#166534' },
  emptyText: { fontSize: 13, color: '#999', textAlign: 'center', paddingVertical: 20 },

  // History tabs (Received / Withdraw)
  historyTabRow: { flexDirection: 'row', backgroundColor: '#f0f0f0', borderRadius: 10, padding: 4, marginTop: 10, marginBottom: 4 },
  historyTabBtn: { flex: 1, paddingVertical: 8, borderRadius: 8, alignItems: 'center' },
  historyTabBtnActive: { backgroundColor: '#6F42C1' },
  historyTabText: { fontSize: 12, fontWeight: '700', color: '#666' },
  historyTabTextActive: { color: '#fff' },

  // Payment-proof thumbnail in Received history (tap for full image)
  proofRow: { marginTop: 8, flexDirection: 'row', alignItems: 'center', gap: 8, backgroundColor: '#f5f0fb', borderRadius: 10, padding: 8, borderWidth: 1, borderColor: '#e6dbf5' },
  proofThumb: { width: 52, height: 52, borderRadius: 8, backgroundColor: '#e9ecef' },
  proofLink: { flex: 1, color: '#6F42C1', fontWeight: '700', fontSize: 11 },

  // Withdraw modal
  modalOverlay: { flex: 1, backgroundColor: 'rgba(0,0,0,0.5)', justifyContent: 'center', alignItems: 'center', padding: 24 },
  modalCard: { backgroundColor: '#fff', borderRadius: 16, padding: 20, width: '100%' },
  modalTitle: { fontSize: 18, fontWeight: '800', color: '#333', textAlign: 'center' },
  modalSub: { fontSize: 13, color: '#6F42C1', textAlign: 'center', marginTop: 4, marginBottom: 16, fontWeight: '600' },
  amountRow: { flexDirection: 'row', alignItems: 'center', backgroundColor: '#f8f8f8', borderRadius: 12, paddingHorizontal: 14, marginBottom: 16, borderWidth: 1, borderColor: '#eee', overflow: 'hidden' },
  rupee: { fontSize: 24, fontWeight: '800', color: '#10b981', marginRight: 4 },
  amountInput: { flex: 1, fontSize: 24, fontWeight: '800', color: '#333', paddingVertical: 12, minWidth: 0 },
  modalActions: { flexDirection: 'row', gap: 10 },
  modalBtn: { flex: 1, paddingVertical: 12, borderRadius: 10, alignItems: 'center' },
  modalCancel: { backgroundColor: '#f0f0f0' },
  modalCancelText: { color: '#666', fontWeight: '700', fontSize: 14 },
  modalConfirm: { backgroundColor: '#6F42C1' },
  modalConfirmText: { color: '#fff', fontWeight: '800', fontSize: 14 },

  // Full-screen image viewer
  imageModalBackdrop: { flex: 1, backgroundColor: 'rgba(0,0,0,0.92)', justifyContent: 'center', alignItems: 'center' },
  imageModalImg: { width: '95%', height: '80%' },
  imageModalCloseRow: { position: 'absolute', top: 0, left: 0, right: 0, flexDirection: 'row', justifyContent: 'flex-end', padding: 16, paddingTop: 48 },
  imageModalClose: { backgroundColor: 'rgba(255,255,255,0.15)', borderRadius: 20, padding: 8 },
});
