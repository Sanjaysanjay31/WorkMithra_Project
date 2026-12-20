import { WorkerVoiceAlerts } from '@/components/worker-voice-alerts';
import { requestSpeech } from '@/lib/worker-request-speech';
import { Listen } from '@/components/access';
import { bookingDateLabel, ui, useUiLanguage, displayLabel, localError, localMessage } from '@/lib/ui';
import Avatar from '@/components/avatar';
import BottomNav from '@/components/bottom-nav';
import FrameModal from '@/components/frame-modal';
import { authFetch, expectJson, getAuth, readApiError } from '@/lib/api';
import { BookingStatus, isActiveStatus, normalizeBookingStatus } from '@/lib/booking-status';
import { formatBookingDateTime, isBookingDateTimePast } from '@/lib/format';
import { pickImageWithPreview } from '@/lib/image-picker';
import { platformShadow } from '@/lib/shadow';
import { uploadMultipart } from '@/lib/upload';
import { ensureSocket, onBookingOtpRequested, onBookingRequest, onBookingStatusChanged, onPaymentReceived } from '@/lib/socket';
import { storage } from '@/lib/storage';
import { BookingOTPRequestResponse, BookingResponse, ReviewResponse } from '@/lib/types';
import { Ionicons } from '@expo/vector-icons';
import { Stack, useFocusEffect, useRouter } from 'expo-router';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Alert, Image, KeyboardAvoidingView, Modal, Platform,
RefreshControl, ScrollView, StyleSheet, Text, TextInput, TouchableOpacity, View } from 'react-native';

// Same Present/Past split as the client's bookings screen: Present holds
// actionable requests, Past is the history with completed/not-completed
// outcomes.
type Tab = 'present' | 'past';

type Request = {
  id: string;
  client_id: string;
  client: string;
  avatar?: string;
  job: string;
  serviceId?: number | null;
  skill?: string | null;
  cancelled?: boolean;
  date: string;
  booking_date?: string | null;
  booking_time?: string | null;
  started_at?: string | null;
  ended_at?: string | null;
  /** Display amount: agreed price once locked, else the current proposal. */
  price: number;
  estimated_price: number;
  final_price: number;
  original_agreed_price?: number | null;
  proposed_final_price?: number | null;
  price_approval_required?: boolean;
  price_proposed_by: 'user' | 'worker' | null;
  /** Canonical lifecycle status from the server. */
  canonical: BookingStatus;
  /** UI action state for present requests, following the sequential workflow:
   * pending -> accepted (upcoming) -> in_progress -> work_completed ->
   * work_reported -> client_confirmed -> payment_completed ->
   * payment_proof_submitted -> completed */
  status: 'pending' | 'accepted' | 'in_progress' | 'work_completed' | 'work_reported' | 'proof_submitted' | 'awaiting_payment';
};

function formatUtcTimestamp(iso?: string | null): string {
  if (!iso) return '';
  const hasTz = /[Zz]|[+-]\d{2}:\d{2}$/.test(iso);
  const d = new Date(hasTz ? iso : `${iso}Z`);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

/** Shape server bookings into request rows (the full list — Present/Past
 * splitting happens at render time, so live status changes move cards between
 * tabs automatically). */
function mapRequests(data: BookingResponse[]): Request[] {
  // Client name/avatar come embedded on each booking — no extra requests.
  return data.map((b) => {
    const info = b.user;
    const status = normalizeBookingStatus(b.status);
    const estimated = Number(b.estimated_price ?? 0);
    const final = Number(b.final_price ?? 0);
    return {
      id: String(b.id),
      client_id: String(b.user_id),
      client: info?.full_name || `${ui("User")} ${b.user_id}`,
      avatar: info?.profile_image || undefined,
      serviceId: b.service_id,
      skill: b.worker?.skill,
      cancelled: b.status === 'cancelled',
      job: b.problem_description || 'General Service',
      date: formatBookingDateTime(b.booking_date, b.booking_time) || 'Date not set',
      booking_date: b.booking_date,
      booking_time: b.booking_time,
      started_at: b.started_at ?? null,
      ended_at: b.ended_at ?? null,
      estimated_price: estimated,
      final_price: final,
      original_agreed_price: b.original_agreed_price ?? null,
      proposed_final_price: b.proposed_final_price ?? null,
      price_approval_required: Boolean(b.price_approval_required),
      price_proposed_by: b.price_proposed_by ?? null,
      price: final || estimated,
      canonical: status,
      status: (status === 'upcoming'
        ? 'accepted'
        : status === 'in_progress'
          ? 'in_progress'
          : status === 'work_completed'
            ? 'work_completed'
            : status === 'work_reported'
              ? 'work_reported'
              : status === 'payment_proof_submitted'
                ? 'proof_submitted'
                : status === 'awaiting_payment'
                  ? 'awaiting_payment'
                  : 'pending') as Request['status'],
    };
  });
}

/** Same Present/Past rule as the client's bookings: a request is past once
 * it reached a terminal state. Datetime expiry is ignored — workflow completion
 * is what matters, not the scheduled slot. */
function isPastRequest(r: Request): boolean {
  return !isActiveStatus(r.canonical);
}

/** Status pill colors/labels — mirrors the client's bookings screen, phrased
 * from the worker's side. The Past tab describes OUTCOMES ("Not completed",
 * "Not accepted") rather than still-open states. */
function statusColor(r: Request, isPast: boolean, paid?: Set<string>) {
  if (r.cancelled) return {bg:'#fee2e2',fg:'#991b1b',label:ui("Booking cancelled")};
  if (r.canonical === 'rated') return {bg:'#dcfce7',fg:'#166534',label:ui("Rating submitted")};
  if (r.canonical === 'completed') return { bg: '#dcfce7', fg: '#166534', label: ui("✓ Completed") };
  if (r.canonical === 'rejected') return { bg: '#fee2e2', fg: '#991b1b', label: ui("✗ Rejected") };
  if (r.canonical === 'unpaid') return { bg: '#fee2e2', fg: '#991b1b', label: ui("⚠ Unpaid") };
  if (r.canonical === 'not_completed') return { bg: '#fee2e2', fg: '#991b1b', label: ui("⏱ Not completed") };
  if (r.canonical === 'client_not_completed') return { bg: '#fee2e2', fg: '#991b1b', label: ui("⏱ Not completed") };
  // Flagged as not done — stays in Present (amber) until the review closes it.
  if (r.canonical === 'not_completed_pending_review') return { bg: '#ffedd5', fg: '#9a3412', label: ui("⏱ Not completed · review pending") };
  if (r.canonical === 'in_progress') return { bg: '#e0e7ff', fg: '#3730a3', label: ui("🔨 Work in Progress") };
  if (r.canonical === 'work_completed') return { bg: '#dbeafe', fg: '#1e40af', label: ui("🔧 Work marked complete") };
  if (r.canonical === 'work_reported') return { bg: '#ede9fe', fg: '#5b21b6', label: ui("📋 Report submitted") };
  if (r.canonical === 'client_confirmed') return { bg: '#fef3c7', fg: '#92400e', label: ui("👁 Client confirmed") };
  if (r.canonical === 'payment_completed') return { bg: '#d1fae5', fg: '#065f46', label: ui("💰 Payment done") };
  if (r.canonical === 'payment_proof_submitted') return { bg: '#d1fae5', fg: '#065f46', label: ui("📤 Proof submitted") };
  if (r.canonical === 'awaiting_payment') {
    return paid?.has(r.id)
      ? { bg: '#dcfce7', fg: '#166534', label: ui("💰 Paid ✓") }
      : { bg: '#fef3c7', fg: '#92400e', label: ui("💳 Awaiting payment") };
  }
  if (isPast) {
    if (r.canonical === 'pending') return { bg: '#f3f4f6', fg: '#6b7280', label: ui("✗ Not accepted") };
    return { bg: '#ffedd5', fg: '#9a3412', label: ui("⏱ Not completed") };
  }
  if (r.canonical === 'pending') return { bg: '#fef3c7', fg: '#92400e', label: ui("⏳ Pending") };
  return { bg: '#dbeafe', fg: '#1e40af', label: ui("✓ Accepted") };
}

export default function WorkerBookings() {
  useUiLanguage();
  const router = useRouter();
  const [tab, setTab] = useState<Tab>('present');
  const [requests, setRequests] = useState<Request[]>([]);
  const [serviceNames, setServiceNames] = useState<Record<number,string>>({});
  const needsCatalog = requests.some(r => r.serviceId != null);
  useEffect(() => {
    if (!needsCatalog || Platform.OS !== 'web') return;
    let live = true;
    void (async () => {
      try {
        const services = await expectJson<{id:number; service_name:string}[]>(
          await authFetch('/services/?limit=200'), 'Could not load services');
        if (live) setServiceNames(Object.fromEntries(services.map(s => [s.id, s.service_name])));
      } catch { /* The booking description is still usable without the catalog. */ }
    })();
    return () => { live = false; };
  }, [needsCatalog]);
  const [loading, setLoading] = useState(true);
  // A failed load is NOT an empty inbox — render it distinctly with a retry.
  const [loadError, setLoadError] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [quoteFor, setQuoteFor] = useState<Request | null>(null);
  const [quoteAmount, setQuoteAmount] = useState('');
  // Work-report modal state (the "Work Done" flow): photos of the finished
  // job + optional note + the amount when the price was never agreed.
  const [reportFor, setReportFor] = useState<Request | null>(null);
  const [reportNote, setReportNote] = useState('');
  const [reportAmount, setReportAmount] = useState('');
  const [reportImages, setReportImages] = useState<{ url: string; preview: string }[]>([]);
  const [uploadingReportImage, setUploadingReportImage] = useState(false);
  const [submittingReport, setSubmittingReport] = useState(false);
  // Booking ids the client has PAID — flipped live by the 'payment_received'
  // socket event so the awaiting-payment card shows "Paid ✓" immediately.
  const [paidBookings, setPaidBookings] = useState<Set<string>>(new Set());
  // Payment proof image URL per booking (the client submits it after paying).
  // The worker previews it to confirm the payment actually happened.
  const [paymentProofs, setPaymentProofs] = useState<Record<string, string>>({});
  // Full-screen viewer for the payment-proof / report image.
  const [viewImage, setViewImage] = useState<string | null>(null);
  // Ref-based double-submit guard — state lags a re-render, so rapid taps
  // could fire duplicate PUTs before any `busy` flag renders.
  const actionRef = useRef(false);
  // Restored session id; '' until storage resolves (or when logged out).
  const [uid, setUid] = useState('');
  // Booking ids this worker has ALREADY reviewed — the Past tab swaps the
  // "Review client" button for "View my rating" on those jobs.
  const [reviewedBookings, setReviewedBookings] = useState<Set<string>>(new Set());
  // Booking-scoped Start/End OTP entry state (worker never receives the OTP value).
  const [otpInputs, setOtpInputs] = useState<Record<string, string>>({});
  const [otpMeta, setOtpMeta] = useState<Record<string, { phase: 'start' | 'completion'; expiresAt: string; message: string }>>({});
  const [otpErrors, setOtpErrors] = useState<Record<string, string>>({});
  const [otpBusyId, setOtpBusyId] = useState('');

  useEffect(() => {
    (async () => {
      try {
        const auth = await getAuth();
        if (auth?.id) setUid(String(auth.id));
        const cached = await storage.get('workmithra:cached_worker_bookings');
        if (cached) {
          const parsed = JSON.parse(cached);
          if (Array.isArray(parsed)) setRequests(parsed);
        }
      } catch {}
    })();
  }, []);

  /** Fetch the inbox. silent=true refreshes without the spinner/alerts —
   * used by realtime updates so the UI never flashes mid-scroll. */
  const loadRequests = useCallback(async (workerId: string, silent = false) => {
    if (!workerId) {
      setLoading(false);
      return;
    }
    if (!silent) setLoading(true);
    try {
      // The worker's token scopes this list to their own bookings.
      // limit=100 — the default 20 silently truncates a busy inbox.
      const data: BookingResponse[] = await expectJson(
        await authFetch('/bookings/?limit=100'),
        'Could not load booking requests',
      );
      const mapped = mapRequests(data);
      setRequests(mapped);
      try {
        await storage.set('workmithra:cached_worker_bookings', JSON.stringify(mapped));
      } catch {}
      setLoadError(false);

      // Reviews THIS worker wrote — a completed job that already has one
      // shows "View my rating" instead of "Review client". Failure here only
      // costs the button label, so it must not fail the inbox load.
      try {
        const myReviews: ReviewResponse[] = await expectJson(
          await authFetch('/reviews/?mine=true'),
          'Could not load your reviews',
        );
        setReviewedBookings(
          new Set(myReviews.map((r) => (r.booking_id != null ? String(r.booking_id) : '')).filter(Boolean)),
        );
      } catch {}

      // Payment state + payment-proof images for jobs in the payment chain —
      // the socket event flips the "Paid ✓" badge live, but a worker reopening
      // after the client paid / submitted proof (event missed while offline)
      // still needs the fresh state and the proof image.
      const payChain = data.filter((b) => {
        const s = normalizeBookingStatus(b.status);
        // Include completed/rated too so the proof stays visible in Past
        // after the booking finishes — the worker can still open it full-screen.
        return s === 'awaiting_payment' || s === 'payment_completed' || s === 'payment_proof_submitted' || s === 'completed' || s === 'rated';
      });
      const paidSet = new Set<string>();
      const proofMap: Record<string, string> = {};
      await Promise.all(
        payChain.map(async (b) => {
          try {
            const pay: { payment_status?: string | null; payment_proof_image?: string | null } | null = await expectJson(
              await authFetch(`/payments/booking/${b.id}`),
              'Could not load payment status',
            );
            if (pay && pay.payment_status === 'paid') paidSet.add(String(b.id));
            if (pay && pay.payment_proof_image) proofMap[String(b.id)] = pay.payment_proof_image;
          } catch {}
        }),
      );
      setPaidBookings(paidSet);
      setPaymentProofs(proofMap);
    } catch (e: any) {
      console.warn('Failed to fetch requests', e);
      // Only a loud failure sets the error state; silent (realtime) refreshes
      // must not flip a good inbox into an error screen on a blip.
      if (!silent) setLoadError(true);
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  // Focus-driven refresh: the bottom nav PUSHES screens and back pops them,
  // so this inbox stays mounted while the client's status changes land — and
  // a worker returning here after completing a job elsewhere sees fresh data.
  // First load shows the spinner; re-focus refreshes silently.
  const hasLoadedRef = useRef(false);
  useFocusEffect(
    useCallback(() => {
      if (!uid) return;
      const silent = hasLoadedRef.current;
      hasLoadedRef.current = true;
      void loadRequests(uid, silent);
    }, [loadRequests, uid]),
  );

  const onRefresh = useCallback(async () => {
    setRefreshing(true);
    await loadRequests(uid, true);
    setRefreshing(false);
  }, [loadRequests, uid]);

  // Realtime: a new request pushed by the server refreshes the list, and
  // status/price changes refetch+merge the single booking — completed or
  // rejected cards move from Present to Past automatically because the split
  // is derived from each row's canonical status.
  useEffect(() => {
    if (!uid) return;
    let cancelled = false;
    let offRequest: (() => void) | undefined;
    let offStatus: (() => void) | undefined;
    let offPayment: (() => void) | undefined;
    let offOtp: (() => void) | undefined;
    (async () => {
      // ensureSocket() is async — listeners can only be registered after
      // the socket exists, otherwise they silently no-op.
      await ensureSocket();
      if (cancelled) return;
      offRequest = onBookingRequest(() => {
        void loadRequests(uid, true);
      });
      offStatus = onBookingStatusChanged((data) => {
        void (async () => {
          try {
            const updated: BookingResponse = await expectJson(
              await authFetch(`/bookings/${data.booking_id}`),
              'Could not refresh the booking',
            );
            // A rejected status pushed to the worker by the other party is a cancellation.
            mergeBooking(data.status === 'rejected' && updated.status === 'rejected'
              ? {...updated, status:'cancelled'} : updated);
            // The client just submitted their payment proof — fetch the image
            // right away so the card previews it without a manual refresh.
            if (normalizeBookingStatus(updated.status) === 'payment_proof_submitted') {
              void fetchPaymentProof(String(data.booking_id));
            }
          } catch {}
        })();
      });
      // The client paid via Razorpay — flip the card to "Paid ✓" live.
      offPayment = onPaymentReceived((data) => {
        setPaidBookings((s) => new Set(s).add(String(data.booking_id)));
      });
      // Customer approved proof and generated the Completion OTP (secret-free).
      offOtp = onBookingOtpRequested((data) => {
        if (data.phase !== 'completion') return;
        const id = String(data.booking_id);
        setOtpMeta((prev) => ({
          ...prev,
          [id]: {
            phase: 'completion',
            expiresAt: data.expires_at,
            message: 'Customer approved proof and generated the Completion OTP.',
          },
        }));
      });
    })();
    return () => {
      cancelled = true;
      offRequest?.();
      offStatus?.();
      offPayment?.();
      offOtp?.();
    };
  }, [loadRequests, uid]);

  const present = requests.filter((r) => !isPastRequest(r));
  const past = requests
    .filter(isPastRequest)
    // Newest first in the history tab.
    .sort((a, b) => (b.booking_date || '').localeCompare(a.booking_date || ''));
  const filtered = tab === 'present' ? present : past;

  /** Fetch the client's payment-proof image for ONE booking and store it, so
 * the card shows the proof the moment it arrives (socket event) without
 * waiting for the next focus refresh. */
  async function fetchPaymentProof(bookingId: string) {
    try {
      const pay: { payment_proof_image?: string | null } | null = await expectJson(
        await authFetch(`/payments/booking/${bookingId}`),
        'Could not load payment status',
      );
      if (pay && pay.payment_proof_image) {
        const url = pay.payment_proof_image;
        setPaymentProofs((prev) => (prev[bookingId] === url ? prev : { ...prev, [bookingId]: url }));
      }
    } catch {}
  }

  /** Merge a full server booking into the list (adds it if new). */
  function mergeBooking(b: BookingResponse) {
    const row = mapRequests([b])[0];
    if (!row) return;
    setRequests((rs) =>
      rs.some((x) => x.id === row.id)
        ? rs.map((x) => (x.id === row.id ? row : x))
        : [...rs, row],
    );
  }

  /** Merge a price-negotiation response into the list. */
  function applyUpdate(b: BookingResponse) {
    const estimated = Number(b.estimated_price ?? 0);
    const final = Number(b.final_price ?? 0);
    setRequests((rs) =>
      rs.map((x) =>
        x.id === String(b.id)
          ? { ...x, estimated_price: estimated, final_price: final, price_proposed_by: b.price_proposed_by ?? null, price: final || estimated }
          : x,
      ),
    );
  }

  async function updateStatus(id: string, action: 'accepted' | 'declined') {
    if (actionRef.current) return;
    const r = requests.find((x) => x.id === id);
    if (!r) return;
    actionRef.current = true;

    const backendStatus = action === 'accepted' ? 'upcoming' : 'rejected';
    const errLabel =
      action === 'accepted'
        ? 'Could not accept the booking'
        : 'Could not decline the booking';
    try {
      await expectJson(
        await authFetch(`/bookings/${id}`, {
          method: 'PUT',
          json: { status: backendStatus },
        }),
        errLabel,
      );
    } catch (e: any) {
      Alert.alert(ui("Update failed"), localError(e?.message || 'Could not update the booking. Please try again.'));
      return;
    } finally {
      actionRef.current = false;
    }

    // Update the UI only after the server confirmed the change. Accepting
    // flips the action state; declining updates the canonical status, which
    // moves the card out of Present into the Past tab (the split is derived
    // from status).
    if (action === 'accepted') {
      setRequests((rs) => rs.map((x) => (x.id === id ? { ...x, status: 'accepted', canonical: 'upcoming' } : x)));
    } else {
      setRequests((rs) => rs.map((x) => (x.id === id ? { ...x, canonical: 'rejected' } : x)));
    }

    // No client-side notification POST here: the backend persists and pushes
    // the accepted/declined notification itself, so it also reaches a client
    // who was offline at this moment.
  }

  /** Open the work-report modal ("Work Done"). The amount field is only
   * needed when the price was never agreed during negotiation. */
  function openReportModal(r: Request) {
    setReportNote('');
    setReportImages([]);
    setReportAmount(r.final_price > 0 ? String(r.final_price) : r.estimated_price > 0 ? String(r.estimated_price) : '');
    setReportFor(r);
  }

  /** Pick + upload a booking-scoped work-proof photo (assigned worker only). */
  async function attachReportImage() {
    if (!reportFor || uploadingReportImage) return;
    if (reportImages.length >= 5) {
      Alert.alert(ui("Photo limit"), ui("You can attach up to 5 photos to the work report."));
      return;
    }
    setUploadingReportImage(true);
    try {
      // Uploads go through uploadMultipart (XHR): global fetch rejects
      // { uri, name, type } parts on native with "Unsupported FormDataPart".
      const picked = await pickImageWithPreview();
      if (!picked) { setUploadingReportImage(false); return; }
      const part = picked.part;
      const preview = picked.preview;
      const data = await uploadMultipart<{ url: string }>(`/bookings/${reportFor.id}/upload-proof`, part);
      setReportImages((imgs) => [...imgs, { url: data.url, preview }]);
    } catch (e: any) {
      Alert.alert(ui("Upload failed"), localError(e?.message || 'Could not upload the photo'));
    } finally {
      setUploadingReportImage(false);
    }
  }

  /** Stage 4: Submit completion proof photos + final price.
   * Atomically transitions in_progress -> work_completed -> work_reported and
   * generates a separate Completion OTP for the customer. */
  async function submitWorkReport() {
    if (!reportFor || submittingReport) return;
    if (uploadingReportImage) {
      Alert.alert(ui("Photo still uploading"), ui("Wait for the photo upload to finish, or remove it."));
      return;
    }
    if (reportImages.length === 0) {
      Alert.alert(ui("Proof photo required"), ui("Upload at least 1 photo of the completed work before submitting."));
      return;
    }
    const r = reportFor;
    const needsPrice = r.final_price <= 0;
    const amt = Number(reportAmount);
    if ((needsPrice || reportAmount.trim() !== '') && (!amt || amt <= 0)) {
      Alert.alert(ui("Amount required"), ui("Enter a valid positive final price in ₹."));
      return;
    }
    const priceChanged = r.final_price > 0 && reportAmount.trim() !== '' && Math.abs(amt - r.final_price) > 0.001;
    setSubmittingReport(true);
    try {
      await expectJson(
        await authFetch(`/bookings/${r.id}/complete`, {
          method: 'POST',
          json: {
            note: reportNote.trim() || undefined,
            images: reportImages.map((i) => i.url),
            final_price: (needsPrice || priceChanged) ? amt : undefined,
          },
        }),
        'Could not submit completion proof',
      );
      setRequests((rs) =>
        rs.map((x) =>
          x.id === r.id
            ? {
                ...x,
                canonical: 'work_reported',
                status: 'work_reported',
                original_agreed_price: x.original_agreed_price ?? (x.final_price > 0 ? x.final_price : amt),
                final_price: needsPrice ? amt : x.final_price,
                proposed_final_price: priceChanged ? amt : null,
                price_approval_required: priceChanged,
                price: needsPrice ? amt : x.price,
              }
            : x,
        ),
      );
      setReportFor(null);
      Alert.alert(
        ui("Proof submitted ✓"),
        priceChanged
          ? ui("{name} must review your proof photos, approve the proposed price change (₹{amount}), and tap Work Done · Give OTP. Ask them for the 6-digit Completion OTP and enter it here to verify.", { name: r.client, amount: amt })
          : ui("{name} will review your proof photos and tap Work Done · Give OTP. Ask them for the 6-digit Completion OTP and enter it here to verify.", { name: r.client }),
      );
    } catch (e: any) {
      Alert.alert(ui("Submit failed"), localError(e?.message || 'Could not submit completion proof. Please try again.'));
    } finally {
      setSubmittingReport(false);
    }
  }

  /** Escalate an unpaid job: booking -> unpaid and a negative review is
   * posted on the client automatically (backend does both). */
  function reportNonPayment(r: Request) {
    if (actionRef.current) return;
    Alert.alert(
      ui("Report non-payment?"),
      ui("{name} has not paid for this job. Reporting marks the booking as unpaid and posts a negative review on their account with your work photos. This cannot be undone.", { name: r.client }),
      [
        { text: ui("Cancel"), style: 'cancel' },
        {
          text: ui("Yes, report"),
          style: 'destructive',
          onPress: () => void (async () => {
            actionRef.current = true;
            try {
              const updated: BookingResponse = await expectJson(
                await authFetch(`/bookings/${r.id}/report-nonpayment`, { method: 'POST' }),
                'Could not report non-payment',
              );
              mergeBooking(updated);
              Alert.alert(ui("Reported"), ui("The booking is marked unpaid and the client has been notified."));
            } catch (e: any) {
              Alert.alert(ui("Report failed"), localError(e?.message || 'Please try again.'));
            } finally {
              actionRef.current = false;
            }
          })(),
        },
      ],
    );
  }

  /** Stage 2: Worker reached customer — request a Start OTP (sent securely to customer). */
  async function requestStartOtp(r: Request) {
    if (actionRef.current) return;
    actionRef.current = true;
    setOtpBusyId(r.id);
    setOtpErrors((prev) => ({ ...prev, [r.id]: '' }));
    try {
      const res: BookingOTPRequestResponse = await expectJson(
        await authFetch(`/bookings/${r.id}/otp/request`, {
          method: 'POST',
          json: { phase: 'start' },
        }),
        'Could not send the Start OTP',
      );
      setOtpMeta((prev) => ({
        ...prev,
        [r.id]: {
          phase: res.phase,
          expiresAt: res.expires_at,
          message: res.message,
        },
      }));
      setOtpInputs((prev) => ({ ...prev, [r.id]: '' }));
      Alert.alert(
        ui("Start OTP sent"),
        (res.message && localMessage(res.message)) || ui("Ask {name} for the 6-digit Start OTP to begin work.", { name: r.client }),
      );
    } catch (e: any) {
      const msg = e?.message || 'Could not request Start OTP. Please try again.';
      setOtpErrors((prev) => ({ ...prev, [r.id]: msg }));
      Alert.alert(ui("OTP request failed"), localError(msg));
    } finally {
      actionRef.current = false;
      setOtpBusyId('');
    }
  }

  /** Verify the 6-digit Start OTP shared by the customer to transition upcoming -> in_progress. */
  async function verifyStartOtp(r: Request) {
    if (actionRef.current) return;
    const code = (otpInputs[r.id] || '').trim();
    if (!/^\d{6}$/.test(code)) {
      setOtpErrors((prev) => ({ ...prev, [r.id]: 'Enter the 6-digit Start OTP code.' }));
      return;
    }
    actionRef.current = true;
    setOtpBusyId(r.id);
    setOtpErrors((prev) => ({ ...prev, [r.id]: '' }));
    try {
      const updated: BookingResponse = await expectJson(
        await authFetch(`/bookings/${r.id}/otp/verify`, {
          method: 'POST',
          json: { phase: 'start', otp: code },
        }),
        'Could not verify the Start OTP',
      );
      mergeBooking(updated);
      setOtpInputs((prev) => {
        const next = { ...prev };
        delete next[r.id];
        return next;
      });
      setOtpMeta((prev) => {
        const next = { ...prev };
        delete next[r.id];
        return next;
      });
      Alert.alert(
        ui("Work in Progress ✓"),
        ui("Start OTP verified. Tap Mark as Complete and upload proof photos when the job is finished."),
      );
    } catch (e: any) {
      const msg = e?.message || 'Could not verify Start OTP. Please try again.';
      setOtpErrors((prev) => ({ ...prev, [r.id]: msg }));
      Alert.alert(ui("OTP verification failed"), localError(msg));
    } finally {
      actionRef.current = false;
      setOtpBusyId('');
    }
  }

  /** Verify the 6-digit Completion OTP shared by the customer after proof review (work_reported -> client_confirmed). */
  async function verifyCompletionOtp(r: Request) {
    if (actionRef.current) return;
    if (r.price_approval_required) {
      setOtpErrors((prev) => ({
        ...prev,
        [r.id]: 'Waiting for the customer to approve or decline the proposed price first.',
      }));
      return;
    }
    const code = (otpInputs[r.id] || '').trim();
    if (!/^\d{6}$/.test(code)) {
      setOtpErrors((prev) => ({ ...prev, [r.id]: 'Enter the 6-digit Completion OTP shared by the customer.' }));
      return;
    }
    actionRef.current = true;
    setOtpBusyId(r.id);
    setOtpErrors((prev) => ({ ...prev, [r.id]: '' }));
    try {
      const updated: BookingResponse = await expectJson(
        await authFetch(`/bookings/${r.id}/otp/verify`, {
          method: 'POST',
          json: { phase: 'completion', otp: code },
        }),
        'Could not verify the Completion OTP',
      );
      mergeBooking(updated);
      setOtpInputs((prev) => {
        const next = { ...prev };
        delete next[r.id];
        return next;
      });
      setOtpMeta((prev) => {
        const next = { ...prev };
        delete next[r.id];
        return next;
      });
      Alert.alert(
        ui("Work Confirmed ✓"),
        ui("Completion OTP verified. Once the customer completes payment, mutual reviews will unlock."),
      );
    } catch (e: any) {
      const msg = e?.message || 'Could not verify Completion OTP. Please try again.';
      setOtpErrors((prev) => ({ ...prev, [r.id]: msg }));
      Alert.alert(ui("OTP verification failed"), localError(msg));
    } finally {
      actionRef.current = false;
      setOtpBusyId('');
    }
  }

  /** Flag a job as not completed — the client is notified and the booking
   * enters the pending-review state (NO auto review). The worker is then
   * prompted to review the client; the review submission finalizes it to
   * terminal 'not_completed', which moves it to Past on both sides. */
  function markNotCompleted(r: Request) {
    if (actionRef.current) return;
    Alert.alert(
      ui("Mark as not completed?"),
      ui("{name} will be notified. You then submit your review to finish — the request moves to Past once the review is done.", { name: r.client }),
      [
        { text: ui("Cancel"), style: 'cancel' },
        {
          text: ui("Confirm"),
          style: 'destructive',
          onPress: () => void (async () => {
            actionRef.current = true;
            try {
              const updated: BookingResponse = await expectJson(
                await authFetch(`/bookings/${r.id}/mark-incomplete`, { method: 'POST' }),
                'Could not mark as not completed',
              );
              mergeBooking(updated);
              // Pending-review state — walk the worker straight into the
              // client-review form, which finalizes the booking.
              Alert.alert(
                ui("Marked as not completed ⏱"),
                ui("Submit your review to finish — the request moves to Past once the review is done."),
                [
                  { text: ui("Later"), style: 'cancel' },
                  {
                    text: ui("Review client to finish"),
                    onPress: () => {
                      router.push({
                        pathname: '/user_profile',
                        params: { clientId: r.client_id, clientName: r.client, tab: 'reviews', bookingId: r.id },
                      });
                    },
                  },
                ],
              );
            } catch (e: any) {
              Alert.alert(ui("Failed"), localError(e?.message || 'Please try again.'));
            } finally {
              actionRef.current = false;
            }
          })(),
        },
      ],
    );
  }

  async function acceptPrice(r: Request) {
    if (actionRef.current) return;
    actionRef.current = true;
    try {
      const updated: BookingResponse = await expectJson(
        await authFetch(`/bookings/${r.id}/accept-price`, { method: 'POST' }),
        'Could not accept the price',
      );
      applyUpdate(updated);
      Alert.alert(ui("Price agreed ✓"), ui("Both sides agreed on ₹{amount}.", { amount: Number(updated.final_price) }));
    } catch (e: any) {
      Alert.alert(ui("Could not accept"), localError(e?.message || 'Please try again.'));
    } finally {
      actionRef.current = false;
    }
  }

  async function submitQuote() {
    if (!quoteFor || actionRef.current) return;
    const amt = Number(quoteAmount);
    if (!amt || amt <= 0) {
      Alert.alert(ui("Quote"), ui("Please enter a valid amount in ₹"));
      return;
    }
    const r = quoteFor;
    actionRef.current = true;
    try {
      const updated: BookingResponse = await expectJson(
        await authFetch(`/bookings/${r.id}/propose-price`, {
          method: 'POST',
          json: { amount: amt },
        }),
        'Could not send the quote',
      );
      // The server notifies the client about the quote — no client-side
      // notification here, that would duplicate the message.
      applyUpdate(updated);
    } catch (e: any) {
      Alert.alert(ui("Quote not sent"), localError(e?.message || 'Could not send the quote. Please try again.'));
      return;
    } finally {
      actionRef.current = false;
    }

    setQuoteFor(null);
    setQuoteAmount('');
    Alert.alert(ui("Quote sent"), ui("₹{amount} sent to {name}.", { amount: amt, name: r.client }));
  }

  function openClient(r: Request) {
    router.push({ pathname: '/user_profile', params: { clientId: r.client_id, clientName: r.client } });
  }

  /** Title of the quote modal depends on where the negotiation stands. */
  const quoteModalTitle = !quoteFor
    ? ''
    : quoteFor.estimated_price > 0 && quoteFor.price_proposed_by === 'user'
      ? 'Counter-offer'
      : quoteFor.estimated_price > 0
        ? 'Update your quote'
        : 'Send price quote';

  /** The price-negotiation panel on each request card. */
  function renderPricePanel(r: Request) {
    // Agreed & locked — nothing more to do here.
    if (r.final_price > 0) {
      return (
        <View style={styles.agreedRow}>
          <Ionicons name="checkmark-circle" size={13} color="#10b981" />
          <Text style={styles.agreedTag}>{ui("Agreed · ₹")}{r.final_price}</Text>
        </View>
      );
    }
    // The client put a number on the table — accept it or counter.
    if (r.estimated_price > 0 && r.price_proposed_by === 'user') {
      return (
        <View style={styles.quoteCard}>
          <View style={styles.quoteHead}>
            <Ionicons name="pricetag" size={13} color="#6F42C1" />
            <Text style={styles.quoteText} numberOfLines={1}>{r.client} {ui("proposed ₹")}{r.estimated_price}</Text>
          </View>
          <View style={styles.quoteActions}>
            <TouchableOpacity accessibilityRole="button"
              style={styles.acceptQuoteBtn}
              onPress={(e) => { e.stopPropagation?.(); acceptPrice(r); }}
            >
              <Ionicons name="checkmark" size={13} color="#fff" />
              <Text style={styles.acceptQuoteText}>{ui("Accept ₹")}{r.estimated_price}</Text>
            </TouchableOpacity>
            <TouchableOpacity accessibilityRole="button"
              style={styles.counterBtn}
              onPress={(e) => { e.stopPropagation?.(); setQuoteAmount(''); setQuoteFor(r); }}
            >
              <Text style={styles.counterText}>{ui("Counter")}</Text>
            </TouchableOpacity>
          </View>
        </View>
      );
    }
    // Our own quote is on the table — waiting for the client.
    if (r.estimated_price > 0) {
      return (
        <TouchableOpacity accessibilityRole="button"
          style={styles.waitingRow}
          onPress={(e) => { e.stopPropagation?.(); setQuoteAmount(String(r.estimated_price)); setQuoteFor(r); }}
        >
          <Ionicons name="time" size={13} color="#f59e0b" />
          <Text style={styles.waitingText} numberOfLines={1}>{ui("You quoted ₹")}{r.estimated_price} {ui("· waiting for client")}</Text>
        </TouchableOpacity>
      );
    }
    // No price yet — open with a quote.
    return (
      <TouchableOpacity accessibilityRole="button"
        style={styles.quoteBtn}
        onPress={(e) => { e.stopPropagation?.(); setQuoteAmount(r.price > 0 ? String(r.price) : ''); setQuoteFor(r); }}
      >
        <Ionicons name="pricetag-outline" size={13} color="#6F42C1" />
        <Text style={styles.quoteBtnText}>{ui("Send Quote")}</Text>
      </TouchableOpacity>
    );
  }

  return (
    <View style={styles.screen}>
      <Stack.Screen options={{ headerShown: false }} />
      <View style={styles.frame}>
        <Text style={styles.title}>{ui("My Requests")}</Text>
        {!loading && !loadError && <WorkerVoiceAlerts key={uid} worker={uid} rows={requests}
          paid={paidBookings} otp={otpMeta} label={row => statusColor(row, isPastRequest(row), paidBookings).label} />}

        <View style={styles.tabRow}>
          <TouchableOpacity accessibilityRole="button" style={[styles.tabBtn, tab === 'present' && styles.tabBtnActive]} onPress={() => setTab('present')}>
            <Text style={[styles.tabText, tab === 'present' && styles.tabTextActive]}>{ui("Present Requests")}</Text>
          </TouchableOpacity>
          <TouchableOpacity accessibilityRole="button" style={[styles.tabBtn, tab === 'past' && styles.tabBtnActive]} onPress={() => setTab('past')}>
            <Text style={[styles.tabText, tab === 'past' && styles.tabTextActive]}>{ui("Past Requests")}</Text>
          </TouchableOpacity>
        </View>

        <ScrollView
          contentContainerStyle={{ paddingBottom: 100 }}
          showsVerticalScrollIndicator={false}
          refreshControl={
            <RefreshControl refreshing={refreshing} onRefresh={onRefresh} colors={['#6F42C1']} tintColor="#6F42C1" />
          }
        >
          {loading ? (
            <ActivityIndicator color="#6F42C1" style={{ marginTop: 30 }} />
          ) : loadError && requests.length === 0 ? (
            <View style={styles.errorBox}>
              <Ionicons name="cloud-offline-outline" size={36} color="#ccc" />
              <Text style={styles.errorText}>{ui("Couldn't load booking requests.")}</Text>
              <TouchableOpacity accessibilityRole="button" style={styles.retryBtn} onPress={() => void loadRequests(uid)}>
                <Text style={styles.retryText}>{ui("Retry")}</Text>
              </TouchableOpacity>
            </View>
          ) : filtered.length === 0 ? (
            <Text style={styles.empty}>{tab === 'present' ? ui("No present requests") : ui("No past requests yet")}</Text>
          ) : (
            filtered.map((r) => {
              const isPast = isPastRequest(r);
              const sc = statusColor(r, isPast, paidBookings);
              const speech = requestSpeech(r, sc.label, otpMeta[r.id]?.phase,
                r.serviceId != null ? serviceNames[r.serviceId] : undefined);
              return (
              <View key={r.id} style={styles.card}>
                <TouchableOpacity accessibilityRole="button"
                  style={styles.leftCol}
                  activeOpacity={0.8}
                  onPress={() => openClient(r)}
                  accessibilityLabel={ui("View {name} profile", { name: r.client })}
                >
                  <Avatar uri={r.avatar} name={r.client} size={60} style={styles.avatar} />
                </TouchableOpacity>
                <View style={styles.rightCol}>
                  <View style={styles.headerRow}>
                    <TouchableOpacity accessibilityRole="button"
                      style={{ flex: 1 }}
                      activeOpacity={0.75}
                      onPress={() => openClient(r)}
                    >
                      <Text style={styles.client} numberOfLines={1}>{r.client}</Text>
                    </TouchableOpacity>
                    <View style={[styles.statusPill, { backgroundColor: sc.bg }]}>
                      <Text style={[styles.statusText, { color: sc.fg }]}>{sc.label}</Text>
                    </View>
                  </View>
                  <Listen text={speech.text} bookingFallback={speech.localText} />
                  <Text style={styles.job} numberOfLines={1}>{r.job === 'General Service' ? ui('General Service') : r.job}</Text>
                  <View style={styles.metaRow}>
                    <View style={styles.dateRow}>
                      <Ionicons name="calendar-outline" size={11} color="#888" />
                      <Text style={styles.date}>{bookingDateLabel(r.date)}</Text>
                    </View>
                    <Text style={styles.price}>{r.price > 0 ? `₹${r.price}` : ui("Quote pending")}</Text>
                  </View>
                  {(r.started_at || r.ended_at) && (
                    <View style={styles.timeMetaRow}>
                      {!!r.started_at && (
                        <Text style={styles.timeMetaText}>{ui("Started:")} {formatUtcTimestamp(r.started_at)}</Text>
                      )}
                      {!!r.ended_at && (
                        <Text style={styles.timeMetaText}>{ui("Ended:")} {formatUtcTimestamp(r.ended_at)}</Text>
                      )}
                    </View>
                  )}

                  {!isPast && renderPricePanel(r)}

                  {/* Gate on the CANONICAL status, not the UI action state: the
                      action state falls back to 'pending' for workflow stages
                      like client_confirmed / payment_completed, which wrongly
                      showed Accept/Decline on paid bookings. */}
                  {!isPast && r.canonical === 'pending' && (
                    <View style={styles.actions}>
                      <TouchableOpacity accessibilityRole="button"
                        style={[styles.actionBtn, styles.acceptBtn, r.price <= 0 && { opacity: 0.5 }]}
                        disabled={r.price <= 0}
                        onPress={(e) => { e.stopPropagation?.(); updateStatus(r.id, 'accepted'); }}
                      >
                        <Ionicons name="checkmark" size={13} color="#fff" />
                        <Text style={styles.acceptText}>{ui("Accept")}</Text>
                      </TouchableOpacity>
                      <TouchableOpacity accessibilityRole="button"
                        style={[styles.actionBtn, styles.declineBtn]}
                        onPress={(e) => { e.stopPropagation?.(); updateStatus(r.id, 'declined'); }}
                      >
                        <Ionicons name="close" size={13} color="#666" />
                        <Text style={styles.declineText}>{ui("Decline")}</Text>
                      </TouchableOpacity>
                    </View>
                  )}
                  {!isPast && r.canonical === 'upcoming' && (
                    <View style={styles.otpPanel}>
                      <View style={styles.acceptedRow}>
                        <Ionicons name="key-outline" size={13} color="#3730a3" />
                        <Text style={styles.otpPanelTitle}>{ui("Accepted · Verify arrival with Start OTP")}</Text>
                      </View>
                      <TouchableOpacity accessibilityRole="button"
                        style={[styles.otpRequestBtn, otpBusyId === r.id && { opacity: 0.6 }]}
                        disabled={otpBusyId === r.id}
                        onPress={(e) => { e.stopPropagation?.(); void requestStartOtp(r); }}
                      >
                        <Ionicons name="navigate-outline" size={13} color="#fff" />
                        <Text style={styles.otpRequestText}>
                          {otpMeta[r.id]?.phase === 'start' ? ui("Resend Start OTP") : ui("Reached Customer")}
                        </Text>
                      </TouchableOpacity>
                      {otpMeta[r.id]?.phase === 'start' && (
                        <Text style={styles.otpMetaHint}>{ui("Start OTP sent to")} {r.client} {ui("· expires at")} {formatUtcTimestamp(otpMeta[r.id].expiresAt) || ui("soon")}
                        </Text>
                      )}
                      <View style={styles.otpInputRow}>
                        <TextInput
                          style={styles.otpInput}
                          accessibilityLabel={ui("6-digit Start OTP")} placeholder={ui("6-digit Start OTP")}
                          placeholderTextColor="#9ca3af"
                          keyboardType="number-pad"
                          maxLength={6}
                          value={otpInputs[r.id] || ''}
                          onChangeText={(text) => {
                            const digits = text.replace(/\D/g, '').slice(0, 6);
                            setOtpInputs((prev) => ({ ...prev, [r.id]: digits }));
                            if (otpErrors[r.id]) setOtpErrors((prev) => ({ ...prev, [r.id]: '' }));
                          }}
                        />
                        <TouchableOpacity accessibilityRole="button"
                          style={[styles.otpVerifyBtn, otpBusyId === r.id && { opacity: 0.6 }]}
                          disabled={otpBusyId === r.id}
                          onPress={(e) => { e.stopPropagation?.(); void verifyStartOtp(r); }}
                        >
                          {otpBusyId === r.id
                            ? <ActivityIndicator size="small" color="#fff" />
                            : <Text style={styles.otpVerifyText}>{ui("Submit")}</Text>}
                        </TouchableOpacity>
                      </View>
                      {!!otpErrors[r.id] && <Text style={styles.otpErrorText}>{localError(otpErrors[r.id])}</Text>}
                      <TouchableOpacity accessibilityRole="button"
                        style={styles.notCompleteRowBtn}
                        onPress={(e) => { e.stopPropagation?.(); markNotCompleted(r); }}
                      >
                        <Ionicons name="warning-outline" size={13} color="#991b1b" />
                        <Text style={styles.notCompleteSmallText}>{ui("Mark not complete")}</Text>
                      </TouchableOpacity>
                    </View>
                  )}
                  {!isPast && r.canonical === 'in_progress' && (
                    <View style={styles.otpPanel}>
                      <View style={styles.otpInputRow}>
                        <View style={[styles.otpInput, styles.otpInputDone]}>
                          <Text style={styles.otpInputDoneText}>{ui("Start OTP verified")}</Text>
                        </View>
                        <View style={[styles.otpVerifyBtn, styles.otpVerifyDoneBtn]}>
                          <Text style={styles.otpVerifyText}>{ui("Submit")}</Text>
                        </View>
                      </View>
                      <View style={styles.inProgressChip}>
                        <Ionicons name="construct-outline" size={12} color="#3730a3" />
                        <Text style={styles.inProgressChipText}>{ui("Work in Progress")}</Text>
                      </View>
                      <TouchableOpacity accessibilityRole="button"
                        style={styles.completeBtnFull}
                        onPress={(e) => { e.stopPropagation?.(); openReportModal(r); }}
                      >
                        <Ionicons name="camera-outline" size={13} color="#fff" />
                        <Text style={styles.completeText}>{ui("Mark as Complete")}</Text>
                      </TouchableOpacity>
                      <TouchableOpacity accessibilityRole="button"
                        style={styles.notCompleteRowBtn}
                        onPress={(e) => { e.stopPropagation?.(); markNotCompleted(r); }}
                      >
                        <Ionicons name="warning-outline" size={13} color="#991b1b" />
                        <Text style={styles.notCompleteSmallText}>{ui("Mark not complete")}</Text>
                      </TouchableOpacity>
                    </View>
                  )}
                  {!isPast && r.status === 'work_completed' && (
                    <View style={styles.acceptedActionsColumn}>
                      <View style={styles.acceptedRow}>
                        <Ionicons name="checkmark-circle" size={13} color="#10b981" />
                        <Text style={styles.acceptedTag}>{ui("Work marked complete")}</Text>
                      </View>
                      <TouchableOpacity accessibilityRole="button"
                        style={styles.completeBtnFull}
                        onPress={(e) => { e.stopPropagation?.(); openReportModal(r); }}
                      >
                        <Ionicons name="camera-outline" size={13} color="#fff" />
                        <Text style={styles.completeText}>{ui("Submit Work Report")}</Text>
                      </TouchableOpacity>
                    </View>
                  )}
                  {!isPast && r.status === 'work_completed' && (
                    <View style={styles.awaitingActions}>
                      <TouchableOpacity accessibilityRole="button"
                        style={styles.nonPayBtn}
                        onPress={(e) => { e.stopPropagation?.(); reportNonPayment(r); }}
                      >
                        <Ionicons name="warning-outline" size={13} color="#991b1b" />
                        <Text style={styles.nonPayText}>{ui("Report non-payment")}</Text>
                      </TouchableOpacity>
                    </View>
                  )}
                  {!isPast && r.status === 'work_reported' && (
                    <View style={styles.otpPanel}>
                      <View style={styles.acceptedRow}>
                        <Ionicons name="key-outline" size={13} color="#3730a3" />
                        <Text style={styles.otpPanelTitle}>
                          {otpMeta[r.id]?.phase === 'completion'
                            ? ui("Client ready · Enter Completion OTP")
                            : ui("Proof submitted · Verify Completion OTP")}
                        </Text>
                      </View>
                      <Text style={styles.otpMetaHint}>
                        {otpMeta[r.id]?.phase === 'completion'
                          ? ui("{name} approved proof and generated the OTP · expires at {time}", { name: r.client, time: formatUtcTimestamp(otpMeta[r.id].expiresAt) || ui('soon') })
                          : ui("Ask {name} to inspect proof, tap \"Work Done · Give OTP\", and share the 6-digit code with you.", { name: r.client })}
                      </Text>
                      {r.price_approval_required && r.proposed_final_price != null && (
                        <Text style={{ fontSize: 11, color: '#92400e', fontWeight: '600' }}>{ui("Proposed price ₹")}{r.proposed_final_price} {ui("pending customer approval (agreed ₹")}{r.original_agreed_price || r.final_price})
                        </Text>
                      )}
                      <View style={styles.otpInputRow}>
                        <TextInput
                          style={styles.otpInput}
                          accessibilityLabel={ui("6-digit Completion OTP")} placeholder={ui("6-digit Completion OTP")}
                          placeholderTextColor="#9ca3af"
                          keyboardType="number-pad"
                          maxLength={6}
                          editable={!r.price_approval_required}
                          value={otpInputs[r.id] || ''}
                          onChangeText={(text) => {
                            const digits = text.replace(/\D/g, '').slice(0, 6);
                            setOtpInputs((prev) => ({ ...prev, [r.id]: digits }));
                            if (otpErrors[r.id]) setOtpErrors((prev) => ({ ...prev, [r.id]: '' }));
                          }}
                        />
                        <TouchableOpacity accessibilityRole="button"
                          style={[
                            styles.otpVerifyBtn,
                            (otpBusyId === r.id || r.price_approval_required) && { opacity: 0.6 },
                          ]}
                          disabled={otpBusyId === r.id || Boolean(r.price_approval_required)}
                          onPress={(e) => { e.stopPropagation?.(); void verifyCompletionOtp(r); }}
                        >
                          {otpBusyId === r.id
                            ? <ActivityIndicator size="small" color="#fff" />
                            : <Text style={styles.otpVerifyText}>{ui("Verify")}</Text>}
                        </TouchableOpacity>
                      </View>
                      {!!otpErrors[r.id] && <Text style={styles.otpErrorText}>{localError(otpErrors[r.id])}</Text>}
                      <View style={styles.awaitingActions}>
                        <TouchableOpacity accessibilityRole="button"
                          style={styles.nonPayBtn}
                          onPress={(e) => { e.stopPropagation?.(); reportNonPayment(r); }}
                        >
                          <Ionicons name="warning-outline" size={13} color="#991b1b" />
                          <Text style={styles.nonPayText}>{ui("Report non-payment")}</Text>
                        </TouchableOpacity>
                      </View>
                    </View>
                  )}
                  {!isPast && r.canonical === 'client_confirmed' && (
                    <View style={styles.awaitingBox}>
                      <View style={styles.acceptedRow}>
                        <Ionicons name="checkmark-circle" size={13} color="#10b981" />
                        <Text style={[styles.awaitingTag, { color: '#10b981' }]}>{ui("Client confirmed · waiting for payment")}</Text>
                      </View>
                      <View style={styles.awaitingActions}>
                        <TouchableOpacity accessibilityRole="button"
                          style={styles.nonPayBtn}
                          onPress={(e) => { e.stopPropagation?.(); reportNonPayment(r); }}
                        >
                          <Ionicons name="warning-outline" size={13} color="#991b1b" />
                          <Text style={styles.nonPayText}>{ui("Report non-payment")}</Text>
                        </TouchableOpacity>
                      </View>
                    </View>
                  )}
                  {/* Flagged as not done (by either side) — stays in Present
                      until a review is submitted, which moves it to Past. */}
                  {!isPast && r.canonical === 'not_completed_pending_review' && (
                    <View style={styles.awaitingBox}>
                      <View style={styles.acceptedRow}>
                        <Ionicons name="hourglass-outline" size={13} color="#b45309" />
                        <Text style={[styles.awaitingTag, { color: '#b45309' }]}>{ui("Job marked not completed · review pending")}</Text>
                      </View>
                      <View style={styles.awaitingActions}>
                        <TouchableOpacity accessibilityRole="button"
                          style={styles.reviewClientSmallBtn}
                          onPress={(e) => {
                            e.stopPropagation?.();
                            router.push({
                              pathname: '/user_profile',
                              params: { clientId: r.client_id, clientName: r.client, tab: 'reviews', bookingId: r.id },
                            });
                          }}
                        >
                          <Ionicons name={reviewedBookings.has(r.id) ? 'eye-outline' : 'star'} size={13} color="#FFB800" />
                          <Text style={styles.reviewClientSmallText}>
                            {reviewedBookings.has(r.id) ? ui("View my rating") : ui("Review client to finish")}
                          </Text>
                        </TouchableOpacity>
                      </View>
                    </View>
                  )}
                  {!isPast && r.canonical === 'payment_completed' && (
                    <View style={styles.awaitingBox}>
                      <View style={styles.acceptedRow}>
                        <Ionicons name="checkmark-circle" size={13} color="#10b981" />
                        <Text style={[styles.awaitingTag, { color: '#10b981' }]}>{ui("Payment verified")}</Text>
                      </View>
                    </View>
                  )}
                  {!isPast && r.canonical === 'payment_proof_submitted' && (
                    <View style={styles.awaitingBox}>
                      <View style={styles.acceptedRow}>
                        <Ionicons name="checkmark-circle" size={13} color="#10b981" />
                        <Text style={[styles.awaitingTag, { color: '#10b981' }]}>{ui("Payment verified · receipt attached")}</Text>
                      </View>
                      {paymentProofs[r.id] ? (
                        <TouchableOpacity accessibilityRole="button"
                          style={styles.proofImageWrap}
                          activeOpacity={0.85}
                          onPress={(e) => { e.stopPropagation?.(); setViewImage(paymentProofs[r.id]); }}
                        >
                          <Image source={{ uri: paymentProofs[r.id] }} style={styles.proofImageThumb} resizeMode="cover" />
                          <Text style={styles.proofImageLabel}>
                            <Ionicons name="expand-outline" size={11} color="#6F42C1" /> {ui("Tap to view full payment proof")}</Text>
                        </TouchableOpacity>
                      ) : (
                        <Text style={styles.proofImageNone}>{ui("No payment proof image uploaded")}</Text>
                      )}
                      <View style={styles.awaitingActions}>
                        <TouchableOpacity accessibilityRole="button"
                          style={styles.reviewClientSmallBtn}
                          onPress={(e) => {
                            e.stopPropagation?.();
                            router.push({
                              pathname: '/user_profile',
                              params: { clientId: r.client_id, clientName: r.client, tab: 'reviews', bookingId: r.id },
                            });
                          }}
                        >
                          <Ionicons name={reviewedBookings.has(r.id) ? 'eye-outline' : 'star'} size={13} color="#FFB800" />
                          <Text style={styles.reviewClientSmallText}>{reviewedBookings.has(r.id) ? ui("View my rating") : ui("Review client")}</Text>
                        </TouchableOpacity>
                      </View>
                    </View>
                  )}
                  {!isPast && r.status === 'awaiting_payment' && (
                    <View style={styles.awaitingBox}>
                      <View style={styles.acceptedRow}>
                        <Ionicons
                          name={paidBookings.has(r.id) ? 'checkmark-circle' : 'hourglass-outline'}
                          size={13}
                          color={paidBookings.has(r.id) ? '#10b981' : '#b45309'}
                        />
                        <Text style={[styles.awaitingTag, paidBookings.has(r.id) && { color: '#10b981' }]}>
                          {paidBookings.has(r.id) ? ui("Paid ✓ by client") : ui("Waiting for payment · ₹{amount}", { amount: r.final_price || r.price })}
                        </Text>
                      </View>
                      {paidBookings.has(r.id) ? (
                        <View style={styles.awaitingActionsColumn}>
                          <TouchableOpacity accessibilityRole="button"
                            style={styles.reviewClientSmallBtn}
                            onPress={(e) => {
                              e.stopPropagation?.();
                              router.push({
                                pathname: '/user_profile',
                                params: { clientId: r.client_id, clientName: r.client, tab: 'reviews', bookingId: r.id },
                              });
                            }}
                          >
                            <Ionicons name={reviewedBookings.has(r.id) ? 'eye-outline' : 'star'} size={13} color="#FFB800" />
                            <Text style={styles.reviewClientSmallText}>{reviewedBookings.has(r.id) ? ui("View my rating") : ui("Review client")}</Text>
                          </TouchableOpacity>
                          {/* Mark-not-complete on its own full-width row below —
                              side-by-side it clips on narrow phone widths. */}
                          <TouchableOpacity accessibilityRole="button"
                            style={styles.nonPayBtnFull}
                            onPress={(e) => { e.stopPropagation?.(); markNotCompleted(r); }}
                          >
                            <Ionicons name="warning-outline" size={13} color="#991b1b" />
                            <Text style={styles.nonPayText}>{ui("Mark not complete")}</Text>
                          </TouchableOpacity>
                        </View>
                      ) : (
                        <View style={styles.awaitingActions}>
                          <TouchableOpacity accessibilityRole="button"
                            style={styles.nonPayBtn}
                            onPress={(e) => { e.stopPropagation?.(); reportNonPayment(r); }}
                          >
                            <Ionicons name="warning-outline" size={13} color="#991b1b" />
                            <Text style={styles.nonPayText}>{ui("Report non-payment")}</Text>
                          </TouchableOpacity>
                        </View>
                      )}
                    </View>
                  )}
                  {isPast && r.canonical === 'not_completed' && (
                    <View>
                      <Text style={{ fontSize: 11, color: '#991b1b', fontWeight: '600' }}>{ui("⏱ Not completed")}</Text>
                      {!reviewedBookings.has(r.id) && (
                        <TouchableOpacity accessibilityRole="button"
                          style={styles.reviewClientBtn}
                          activeOpacity={0.8}
                          onPress={(e) => {
                            e.stopPropagation?.();
                            router.push({
                              pathname: '/user_profile',
                              params: { clientId: r.client_id, clientName: r.client, tab: 'reviews', bookingId: r.id },
                            });
                          }}
                        >
                          <Ionicons name="star" size={15} color="#FFB800" />
                          <Text style={styles.reviewClientText}>{ui("Review client")}</Text>
                        </TouchableOpacity>
                      )}
                    </View>
                  )}
                  {isPast && r.canonical === 'client_not_completed' && (
                    <View>
                      <Text style={{ fontSize: 11, color: '#991b1b', fontWeight: '600' }}>{ui("⏱ Not completed")}</Text>
                      {!reviewedBookings.has(r.id) && (
                        <TouchableOpacity accessibilityRole="button"
                          style={styles.reviewClientBtn}
                          activeOpacity={0.8}
                          onPress={(e) => {
                            e.stopPropagation?.();
                            router.push({
                              pathname: '/user_profile',
                              params: { clientId: r.client_id, clientName: r.client, tab: 'reviews', bookingId: r.id },
                            });
                          }}
                        >
                          <Ionicons name="star" size={15} color="#FFB800" />
                          <Text style={styles.reviewClientText}>{ui("Review client")}</Text>
                        </TouchableOpacity>
                      )}
                    </View>
                  )}
                  {/* Past tab: awaiting_payment bookings — same actions as present tab */}
                  {isPast && r.canonical === 'awaiting_payment' && (
                    <View style={styles.awaitingBox}>
                      <View style={styles.acceptedRow}>
                        <Ionicons
                          name={paidBookings.has(r.id) ? 'checkmark-circle' : 'hourglass-outline'}
                          size={13}
                          color={paidBookings.has(r.id) ? '#10b981' : '#b45309'}
                        />
                        <Text style={[styles.awaitingTag, paidBookings.has(r.id) && { color: '#10b981' }]}>
                          {paidBookings.has(r.id) ? ui("Paid ✓ by client") : ui("Payment not received · ₹{amount}", { amount: r.final_price || r.price })}
                        </Text>
                      </View>
                      {paidBookings.has(r.id) ? (
                        <View style={styles.awaitingActionsColumn}>
                          <TouchableOpacity accessibilityRole="button"
                            style={styles.reviewClientSmallBtn}
                            onPress={(e) => {
                              e.stopPropagation?.();
                              router.push({
                                pathname: '/user_profile',
                                params: { clientId: r.client_id, clientName: r.client, tab: 'reviews', bookingId: r.id },
                              });
                            }}
                          >
                            <Ionicons name={reviewedBookings.has(r.id) ? 'eye-outline' : 'star'} size={13} color="#FFB800" />
                            <Text style={styles.reviewClientSmallText}>{reviewedBookings.has(r.id) ? ui("View my rating") : ui("Review client")}</Text>
                          </TouchableOpacity>
                          <TouchableOpacity accessibilityRole="button"
                            style={styles.nonPayBtnFull}
                            onPress={(e) => { e.stopPropagation?.(); markNotCompleted(r); }}
                          >
                            <Ionicons name="warning-outline" size={13} color="#991b1b" />
                            <Text style={styles.nonPayText}>{ui("Mark not complete")}</Text>
                          </TouchableOpacity>
                        </View>
                      ) : (
                        <View style={styles.awaitingActions}>
                          <TouchableOpacity accessibilityRole="button"
                            style={styles.nonPayBtn}
                            onPress={(e) => { e.stopPropagation?.(); reportNonPayment(r); }}
                          >
                            <Ionicons name="warning-outline" size={13} color="#991b1b" />
                            <Text style={styles.nonPayText}>{ui("Report non-payment")}</Text>
                          </TouchableOpacity>
                        </View>
                      )}
                    </View>
                  )}
                  {isPast && r.canonical === 'completed' && (
                    <View>
                      {/* Client's payment proof stays viewable after completion —
                          tap the thumbnail for the full-screen image. */}
                      {paymentProofs[r.id] ? (
                        <TouchableOpacity accessibilityRole="button"
                          style={styles.proofImageWrap}
                          activeOpacity={0.85}
                          onPress={(e) => { e.stopPropagation?.(); setViewImage(paymentProofs[r.id]); }}
                        >
                          <Image source={{ uri: paymentProofs[r.id] }} style={styles.proofImageThumb} resizeMode="cover" />
                          <Text style={styles.proofImageLabel}>
                            <Ionicons name="expand-outline" size={11} color="#6F42C1" /> {ui("Tap to view full payment proof")}</Text>
                        </TouchableOpacity>
                      ) : null}
                      <TouchableOpacity accessibilityRole="button"
                        style={styles.reviewClientBtn}
                        activeOpacity={0.8}
                        onPress={(e) => {
                          e.stopPropagation?.();
                          router.push({
                            pathname: '/user_profile',
                            params: { clientId: r.client_id, clientName: r.client, tab: 'reviews', bookingId: r.id },
                          });
                        }}
                      >
                        <Ionicons name={reviewedBookings.has(r.id) ? 'eye-outline' : 'star'} size={15} color="#FFB800" />
                        <Text style={styles.reviewClientText}>{reviewedBookings.has(r.id) ? ui("View my rating") : ui("Review client")}</Text>
                      </TouchableOpacity>
                    </View>
                  )}
                  {r.client_id ? (
                    <TouchableOpacity accessibilityRole="button"
                      style={{
                        flexDirection: 'row',
                        alignItems: 'center',
                        gap: 5,
                        marginTop: 8,
                        paddingHorizontal: 10,
                        paddingVertical: 6,
                        borderRadius: 10,
                        borderWidth: 1,
                        borderColor: '#E5DCFF',
                        backgroundColor: '#FAF8FF',
                        alignSelf: 'flex-start',
                      }}
                      activeOpacity={0.8}
                      onPress={(e) => {
                        e.stopPropagation?.();
                        router.push({
                          pathname: '/complaints',
                          params: {
                            bookingId: r.id,
                            reportedId: String(r.client_id),
                            reportedRole: 'user',
                            reportedName: r.client || 'Client',
                            tab: 'raise',
                          },
                        } as any);
                      }}
                    >
                      <Ionicons name="flag-outline" size={13} color="#6F42C1" />
                      <Text style={{ fontSize: 11, fontWeight: '700', color: '#6F42C1' }}>{ui("Report client")}</Text>
                    </TouchableOpacity>
                  ) : null}
                </View>
              </View>
              );
            })
          )}
        </ScrollView>
      </View>
      <FrameModal visible={!!quoteFor} animationType="fade" onRequestClose={() => setQuoteFor(null)}>
        <View style={styles.modalBackdrop}>
          {/* Inside a Modal the window pans (same as ai-assistant) — 'padding' lifts the card exactly above the keyboard. */}
          <KeyboardAvoidingView behavior="padding" style={styles.quoteKav}>
            <View style={styles.modalCard}>
            <Text style={styles.modalTitle}>{displayLabel(quoteModalTitle)}</Text>
            {quoteFor && (
              <Text style={styles.modalSub}>{ui("To")} {quoteFor.client} · {quoteFor.job === 'General Service' ? ui('General Service') : quoteFor.job}</Text>
            )}
            {quoteFor && quoteFor.estimated_price > 0 && (
              <Text style={styles.modalHint}>{ui("Currently on the table: ₹")}{quoteFor.estimated_price}
                {quoteFor.price_proposed_by === 'user' ? ui(" (client’s proposal)") : ui(" (your quote)")}
              </Text>
            )}
            <View style={styles.amountRow}>
              <Text style={styles.rupee}>₹</Text>
              <TextInput
                style={styles.amountInput}
                keyboardType="numeric"
                accessibilityLabel="0" placeholder="0"
                placeholderTextColor="#bbb"
                value={quoteAmount}
                onChangeText={setQuoteAmount}
                autoFocus
              />
            </View>
            <View style={styles.modalActions}>
              <TouchableOpacity accessibilityRole="button" style={[styles.modalBtn, styles.modalCancel]} onPress={() => setQuoteFor(null)}>
                <Text style={styles.modalCancelText}>{ui("Cancel")}</Text>
              </TouchableOpacity>
              <TouchableOpacity accessibilityRole="button" style={[styles.modalBtn, styles.modalSend]} onPress={submitQuote}>
                <Text style={styles.modalSendText}>{ui("Send Offer")}</Text>
              </TouchableOpacity>
            </View>
            </View>
          </KeyboardAvoidingView>
        </View>
      </FrameModal>

      <FrameModal visible={!!reportFor} animationType="fade" onRequestClose={() => !submittingReport && setReportFor(null)}>
        <View style={styles.modalBackdrop}>
          {/* Inside a Modal the window pans (same as ai-assistant) — 'padding' lifts the card exactly above the keyboard. */}
          <KeyboardAvoidingView behavior="padding" style={styles.quoteKav}>
            <ScrollView contentContainerStyle={{ alignItems: 'center' }}>
              <View style={styles.modalCard}>
                <Text style={styles.modalTitle}>{ui("Mark as Complete — Upload Proof")}</Text>
                {reportFor && (
                  <Text style={styles.modalSub}>{ui("For")} {reportFor.client} · {reportFor.job === 'General Service' ? ui('General Service') : reportFor.job}</Text>
                )}
                <Text style={styles.reportHint}>{ui("Upload at least 1 proof photo of the finished work. After you submit, a separate Completion OTP is sent to the customer to verify before Razorpay payment unlocks.")}</Text>

                <TouchableOpacity accessibilityRole="button" style={styles.reportAddPhoto} onPress={attachReportImage} disabled={uploadingReportImage}>
                  {uploadingReportImage
                    ? <ActivityIndicator size="small" color="#6F42C1" />
                    : <Ionicons name="camera-outline" size={16} color="#6F42C1" />}
                  <Text style={styles.reportAddPhotoText}>{uploadingReportImage ? ui("Uploading…") : ui("Add proof photos ({count}/5) *", { count: reportImages.length })}</Text>
                </TouchableOpacity>
                {reportImages.length === 0 && (
                  <Text style={[styles.otpErrorText, { textAlign: 'center', marginTop: 4 }]}>{ui("At least 1 proof photo is required.")}</Text>
                )}
                {reportImages.length > 0 && (
                  <ScrollView horizontal showsHorizontalScrollIndicator={false} style={styles.reportPreviews}>
                    {reportImages.map((img, i) => (
                      <View key={`${img.url}-${i}`} style={styles.reportPreviewWrap}>
                        <Image source={{ uri: img.preview }} style={styles.reportPreview} />
                        <TouchableOpacity accessibilityRole="button"
                          style={styles.reportPreviewRemove}
                          onPress={() => setReportImages((imgs) => imgs.filter((_, j) => j !== i))}
                        >
                          <Ionicons name="close" size={12} color="#fff" />
                        </TouchableOpacity>
                      </View>
                    ))}
                  </ScrollView>
                )}

                <TextInput
                  style={styles.reportNoteInput}
                  accessibilityLabel={ui("Note for the client (optional) — what was done, parts used…")} placeholder={ui("Note for the client (optional) — what was done, parts used…")}
                  placeholderTextColor="#bbb"
                  value={reportNote}
                  onChangeText={setReportNote}
                  multiline
                />

                {reportFor && (
                  <View style={styles.reportAmountBlock}>
                    <Text style={styles.reportAmountLabel}>
                      {reportFor.final_price > 0
                        ? ui("Final price (₹) — agreed ₹{amount}", { amount: reportFor.final_price })
                        : ui("Final price to collect (₹) — required")}
                    </Text>
                    <View style={styles.amountRow}>
                      <Text style={styles.rupee}>₹</Text>
                      <TextInput
                        style={styles.amountInput}
                        keyboardType="numeric"
                        accessibilityLabel="0" placeholder="0"
                        placeholderTextColor="#bbb"
                        value={reportAmount}
                        onChangeText={setReportAmount}
                      />
                    </View>
                    {reportFor.final_price > 0 &&
                      reportAmount.trim() !== '' &&
                      Number(reportAmount) > 0 &&
                      Math.abs(Number(reportAmount) - reportFor.final_price) > 0.001 && (
                        <Text style={styles.otpMetaHint}>{ui("Changing from agreed price ₹")}{reportFor.final_price} {ui("requires customer approval before payment.")}</Text>
                      )}
                  </View>
                )}

                <View style={styles.modalActions}>
                  <TouchableOpacity accessibilityRole="button"
                    style={[styles.modalBtn, styles.modalCancel]}
                    disabled={submittingReport}
                    onPress={() => setReportFor(null)}
                  >
                    <Text style={styles.modalCancelText}>{ui("Cancel")}</Text>
                  </TouchableOpacity>
                  <TouchableOpacity accessibilityRole="button"
                    style={[styles.modalBtn, styles.modalSend, (submittingReport || reportImages.length === 0) && { opacity: 0.6 }]}
                    disabled={submittingReport || reportImages.length === 0}
                    onPress={submitWorkReport}
                  >
                    {submittingReport
                      ? <ActivityIndicator size="small" color="#fff" />
                      : <Text style={styles.modalSendText}>{ui("Submit Report")}</Text>}
                  </TouchableOpacity>
                </View>
              </View>
            </ScrollView>
          </KeyboardAvoidingView>
        </View>
      </FrameModal>

      <Modal visible={!!viewImage} transparent animationType="fade" onRequestClose={() => setViewImage(null)}>
        <TouchableOpacity accessibilityRole="button" style={styles.imageModalBackdrop} activeOpacity={1} onPress={() => setViewImage(null)}>
          {viewImage ? (
            <Image source={{ uri: viewImage }} style={styles.imageModalImg} resizeMode="contain" />
          ) : null}
          <View style={styles.imageModalCloseRow}>
            <TouchableOpacity accessibilityRole="button" style={styles.imageModalClose} onPress={() => setViewImage(null)}>
              <Ionicons name="close" size={20} color="#fff" />
            </TouchableOpacity>
          </View>
        </TouchableOpacity>
      </Modal>

      <BottomNav currentRoute="requests" role="worker" />
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: '#fff' },
  frame: { flex: 1, width: '100%', backgroundColor: '#fff', paddingHorizontal: 14, paddingTop: 14 },
  title: { fontSize: 19, fontWeight: '800', color: '#333', marginBottom: 12, textAlign: 'center' },
  tabRow: { flexDirection: 'row', backgroundColor: '#f0f0f0', borderRadius: 10, padding: 4, marginBottom: 14 },
  tabBtn: { flex: 1, paddingVertical: 9, borderRadius: 8, alignItems: 'center' },
  tabBtnActive: { backgroundColor: '#6F42C1' },
  tabText: { fontSize: 12, fontWeight: '700', color: '#666' },
  tabTextActive: { color: '#fff' },

  card: { flexDirection: 'row', backgroundColor: '#fff', borderRadius: 12, padding: 10, marginBottom: 10, borderWidth: 1, borderColor: '#eee', ...platformShadow('0px 1px 4px rgba(0,0,0,0.06)', '#000', 0, 1, 0.06, 2, 1) },
  leftCol: { width: 64, alignItems: 'center', justifyContent: 'flex-start' },
  avatar: { width: 60, height: 60, borderRadius: 30, backgroundColor: '#e9ecef' },
  rightCol: { flex: 1, paddingLeft: 10 },
  headerRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 6 },
  client: { fontSize: 14, fontWeight: '800', color: '#222', flex: 1 },
  statusPill: { flexShrink: 1, paddingHorizontal: 8, paddingVertical: 3, borderRadius: 10 },
  statusText: { fontSize: 10, fontWeight: '800' },
  job: { fontSize: 12, color: '#666', marginTop: 2 },
  metaRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 4, justifyContent: 'space-between', alignItems: 'center', marginTop: 6 },
  dateRow: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  date: { fontSize: 11, color: '#888' },
  price: { fontSize: 13, fontWeight: '800', color: '#10b981' },

  actions: { flexDirection: 'row', gap: 8, marginTop: 10 },
  actionBtn: { flex: 1, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', paddingVertical: 7, borderRadius: 8, gap: 4 },
  acceptBtn: { backgroundColor: '#10b981' },
  acceptText: { color: '#fff', fontWeight: '800', fontSize: 11 },
  declineBtn: { backgroundColor: '#f0f0f0' },
  declineText: { color: '#666', fontWeight: '700', fontSize: 11 },
  acceptedActions: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8, marginTop: 8 },
  // Column layout — each action gets its own full-width row so nothing
  // squeezes or clips on narrow phone widths.
  acceptedActionsColumn: { marginTop: 8, gap: 6 },
  timeMetaRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 10, marginTop: 4 },
  timeMetaText: { fontSize: 10, fontWeight: '700', color: '#4338ca' },
  otpPanel: { marginTop: 8, gap: 6, backgroundColor: '#eef2ff', borderRadius: 10, padding: 8, borderWidth: 1, borderColor: '#c7d2fe' },
  otpPanelTitle: { color: '#3730a3', fontWeight: '800', fontSize: 12 },
  otpRequestBtn: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 5, paddingVertical: 8, paddingHorizontal: 10, borderRadius: 8, backgroundColor: '#4f46e5' },
  otpRequestText: { color: '#fff', fontWeight: '800', fontSize: 11 },
  otpMetaHint: { fontSize: 10, fontWeight: '600', color: '#3730a3' },
  otpInputRow: { flexDirection: 'row', gap: 6, alignItems: 'center' },
  otpInput: { flex: 1, backgroundColor: '#fff', borderRadius: 8, borderWidth: 1, borderColor: '#c7d2fe', paddingHorizontal: 10, paddingVertical: 7, fontSize: 13, fontWeight: '700', color: '#1e1b4b', letterSpacing: 2 },
  otpVerifyBtn: { paddingVertical: 8, paddingHorizontal: 12, borderRadius: 8, backgroundColor: '#10b981', alignItems: 'center', justifyContent: 'center' },
  otpVerifyText: { color: '#fff', fontWeight: '800', fontSize: 11 },
  otpErrorText: { fontSize: 11, fontWeight: '700', color: '#991b1b' },
  otpInputDone: { justifyContent: 'center', backgroundColor: '#f3f4f6' },
  otpInputDoneText: { fontSize: 11, fontWeight: '700', color: '#6b7280', letterSpacing: 0 },
  otpVerifyDoneBtn: { backgroundColor: '#9ca3af', opacity: 0.65 },
  inProgressChip: { flexDirection: 'row', alignItems: 'center', alignSelf: 'flex-end', gap: 4, backgroundColor: '#e0e7ff', borderRadius: 6, paddingHorizontal: 8, paddingVertical: 3, borderWidth: 1, borderColor: '#c7d2fe' },
  inProgressChipText: { fontSize: 10, fontWeight: '800', color: '#3730a3' },
  acceptedRow: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  acceptedTag: { color: '#10b981', fontWeight: '800', fontSize: 12 },
  acceptedBtnRow: { flexDirection: 'row', gap: 6 },
  completeBtn: { flexDirection: 'row', alignItems: 'center', gap: 4, paddingVertical: 6, paddingHorizontal: 10, borderRadius: 8, backgroundColor: '#6F42C1' },
  completeBtnFull: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 4, paddingVertical: 8, paddingHorizontal: 10, borderRadius: 8, backgroundColor: '#6F42C1' },
  completeText: { color: '#fff', fontWeight: '800', fontSize: 11 },
  notCompleteSmallBtn: { flexDirection: 'row', alignItems: 'center', gap: 4, paddingVertical: 6, paddingHorizontal: 10, borderRadius: 8, borderWidth: 1, borderColor: '#fecaca', backgroundColor: '#fff' },
  notCompleteSmallText: { color: '#991b1b', fontWeight: '800', fontSize: 11 },
  // Full-width "Mark not complete" on its own row (fits on narrow screens).
  notCompleteRowBtn: { flex: 1, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 4, paddingVertical: 7, borderRadius: 8, borderWidth: 1, borderColor: '#fecaca', backgroundColor: '#fff' },
  reviewClientBtn: { marginTop: 8, flexDirection: 'row', paddingVertical: 8, borderRadius: 8, borderWidth: 1, borderColor: '#FFB800', backgroundColor: '#fffbeb', alignItems: 'center', justifyContent: 'center', gap: 5 },
  reviewClientText: { color: '#92400e', fontWeight: '800', fontSize: 12 },

  // --- awaiting payment panel ---
  awaitingBox: { marginTop: 8, backgroundColor: '#fffbeb', borderRadius: 10, padding: 8, borderWidth: 1, borderColor: '#fde68a' },
  awaitingTag: { color: '#b45309', fontWeight: '800', fontSize: 12 },
  awaitingActions: { flexDirection: 'row', gap: 8, marginTop: 8 },
  // Stacked variant — Review on first row, Mark-not-complete on its own
  // full-width row below (fits narrow phones).
  awaitingActionsColumn: { gap: 6, marginTop: 8 },
  reviewClientSmallBtn: { flex: 1, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 4, paddingVertical: 7, borderRadius: 8, borderWidth: 1, borderColor: '#FFB800', backgroundColor: '#fff' },
  reviewClientSmallText: { color: '#92400e', fontWeight: '800', fontSize: 11 },
  nonPayBtn: { flex: 1, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 4, paddingVertical: 7, borderRadius: 8, borderWidth: 1, borderColor: '#fecaca', backgroundColor: '#fff' },
  nonPayBtnFull: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 4, paddingVertical: 7, borderRadius: 8, borderWidth: 1, borderColor: '#fecaca', backgroundColor: '#fff' },
  nonPayText: { color: '#991b1b', fontWeight: '800', fontSize: 11 },
  proofImageWrap: { marginTop: 8, flexDirection: 'row', alignItems: 'center', gap: 8, backgroundColor: '#f5f0fb', borderRadius: 10, padding: 8, borderWidth: 1, borderColor: '#e6dbf5' },
  proofImageThumb: { width: 60, height: 60, borderRadius: 8, backgroundColor: '#e9ecef' },
  proofImageLabel: { flex: 1, color: '#6F42C1', fontWeight: '700', fontSize: 11 },
  proofImageNone: { marginTop: 8, fontSize: 11, color: '#999', fontStyle: 'italic' },
  imageModalBackdrop: { flex: 1, backgroundColor: 'rgba(0,0,0,0.92)', justifyContent: 'center', alignItems: 'center' },
  imageModalImg: { width: '95%', height: '80%' },
  imageModalCloseRow: { position: 'absolute', top: 0, left: 0, right: 0, flexDirection: 'row', justifyContent: 'flex-end', padding: 16, paddingTop: 48 },
  imageModalClose: { backgroundColor: 'rgba(255,255,255,0.15)', borderRadius: 20, padding: 8 },

  // --- work report modal ---
  reportHint: { fontSize: 11, color: '#666', textAlign: 'center', marginTop: 8, lineHeight: 16 },
  reportAddPhoto: { marginTop: 12, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 6, paddingVertical: 9, borderRadius: 8, borderWidth: 1, borderColor: '#6F42C1', backgroundColor: '#f5f0fb' },
  reportAddPhotoText: { color: '#6F42C1', fontWeight: '800', fontSize: 12 },
  reportPreviews: { marginTop: 8 },
  reportPreviewWrap: { marginRight: 6 },
  reportPreview: { width: 60, height: 60, borderRadius: 8, backgroundColor: '#e9ecef' },
  reportPreviewRemove: { position: 'absolute', top: -5, right: -5, width: 18, height: 18, borderRadius: 9, backgroundColor: '#991b1b', alignItems: 'center', justifyContent: 'center' },
  reportNoteInput: { marginTop: 10, minHeight: 60, maxHeight: 100, backgroundColor: '#f8f8f8', borderRadius: 10, borderWidth: 1, borderColor: '#eee', paddingHorizontal: 10, paddingTop: 8, fontSize: 12, color: '#333', textAlignVertical: 'top' },
  reportAmountBlock: { marginTop: 10 },
  reportAmountLabel: { fontSize: 11, fontWeight: '700', color: '#6F42C1', marginBottom: 4 },
  empty: { fontSize: 13, color: '#999', textAlign: 'center', marginTop: 24 },
  errorBox: { alignItems: 'center', paddingVertical: 40 },
  errorText: { marginTop: 10, fontSize: 13, fontWeight: '700', color: '#b91c1c', textAlign: 'center' },
  retryBtn: { marginTop: 12, paddingHorizontal: 18, paddingVertical: 8, borderRadius: 8, backgroundColor: '#6F42C1' },
  retryText: { color: '#fff', fontWeight: '700', fontSize: 12 },

  // --- price negotiation panel ---
  agreedRow: { flexDirection: 'row', alignItems: 'center', gap: 4, marginTop: 8 },
  agreedTag: { color: '#10b981', fontWeight: '800', fontSize: 12 },
  quoteCard: { marginTop: 8, backgroundColor: '#f5f0fb', borderRadius: 10, padding: 8, borderWidth: 1, borderColor: '#e6dbf5' },
  quoteHead: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  quoteText: { fontSize: 12, fontWeight: '700', color: '#4c1d95', flex: 1 },
  quoteActions: { flexDirection: 'row', gap: 8, marginTop: 8 },
  acceptQuoteBtn: { flex: 1.6, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 4, paddingVertical: 7, borderRadius: 8, backgroundColor: '#10b981' },
  acceptQuoteText: { color: '#fff', fontWeight: '800', fontSize: 11 },
  counterBtn: { flex: 1, alignItems: 'center', justifyContent: 'center', paddingVertical: 7, borderRadius: 8, borderWidth: 1, borderColor: '#6F42C1', backgroundColor: '#fff' },
  counterText: { color: '#6F42C1', fontWeight: '800', fontSize: 11 },
  waitingRow: { flexDirection: 'row', alignItems: 'center', gap: 4, marginTop: 8, backgroundColor: '#fffbeb', borderRadius: 8, paddingVertical: 6, paddingHorizontal: 8, borderWidth: 1, borderColor: '#fde68a' },
  waitingText: { color: '#b45309', fontWeight: '700', fontSize: 11, flex: 1 },
  quoteBtn: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 4, paddingVertical: 7, borderRadius: 8, marginTop: 8, borderWidth: 1, borderColor: '#6F42C1', backgroundColor: '#f5f0fb' },
  quoteBtnText: { color: '#6F42C1', fontWeight: '800', fontSize: 11 },

  modalBackdrop: { flex: 1, backgroundColor: 'rgba(0,0,0,0.4)', justifyContent: 'center', alignItems: 'center', padding: 24 },
  quoteKav: { width: '100%', maxWidth: 320, justifyContent: 'center' },
  modalCard: { width: '100%', maxWidth: 320, backgroundColor: '#fff', borderRadius: 14, padding: 16 },
  modalTitle: { fontSize: 16, fontWeight: '800', color: '#333', textAlign: 'center' },
  modalSub: { fontSize: 12, color: '#666', textAlign: 'center', marginTop: 4 },
  modalHint: { fontSize: 11, color: '#6F42C1', textAlign: 'center', marginTop: 6, fontWeight: '600' },
  amountRow: { flexDirection: 'row', alignItems: 'center', backgroundColor: '#f8f8f8', borderRadius: 10, paddingHorizontal: 12, marginTop: 14, borderWidth: 1, borderColor: '#eee' },
  rupee: { fontSize: 22, fontWeight: '800', color: '#10b981', marginRight: 6 },
  amountInput: { flex: 1, fontSize: 22, fontWeight: '800', color: '#333', paddingVertical: 10 },
  modalActions: { flexDirection: 'row', gap: 8, marginTop: 14 },
  modalBtn: { flex: 1, paddingVertical: 11, borderRadius: 10, alignItems: 'center' },
  modalCancel: { backgroundColor: '#f0f0f0' },
  modalCancelText: { color: '#666', fontWeight: '700', fontSize: 13 },
  modalSend: { backgroundColor: '#6F42C1' },
  modalSendText: { color: '#fff', fontWeight: '800', fontSize: 13 },
});
