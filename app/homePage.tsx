import { domainOptions, parseHints, SearchHints } from '@/lib/search-intent';
import { Listen } from '@/components/access';
import { serviceName, ui, localError } from '@/lib/ui';
import Avatar from '@/components/avatar';
import BottomNav from '@/components/bottom-nav';
import FrameModal from '@/components/frame-modal';
import { aiExtract, LangCode, webSTTControlled } from '@/lib/ai';
import { authFetch, expectJson, getAuth, getAuthId } from '@/lib/api';
import { formatPriceFairness } from '@/lib/format';
import { useI18n } from '@/lib/i18n';
import { unreadCount } from '@/lib/notifications';
import { ensureSocket, onNotificationCreated } from '@/lib/socket';
import { WorkerResponse } from '@/lib/types';
import { Ionicons } from '@expo/vector-icons';
import * as Location from 'expo-location';
import { Stack, useFocusEffect, useRouter } from 'expo-router';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
    ActivityIndicator,
    Alert,
    FlatList,
    Platform,
    ScrollView,
    StyleSheet,
    Text,
    TextInput,
    TouchableOpacity,
    View
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

type SortKey = 'wage_asc' | 'wage_desc' | 'experience' | 'rating' | 'location' | 'jobs';
type AvailNow = 'now' | 'today' | null;

export default function HomePage() {
  const router = useRouter();
  const { t, lang } = useI18n();
  const insets = useSafeAreaInsets();
  const [searchQuery, setSearchQuery] = useState('');
  const [workers, setWorkers] = useState<WorkerResponse[]>([]);
  const [loading, setLoading] = useState(false);
  // A failed search must NOT look like "no results" — this drives a distinct
  // error banner with a retry button.
  const [loadError, setLoadError] = useState('');
  const [listening, setListening] = useState(false);
  const [unread, setUnread] = useState(0);

  const [userId, setUserId] = useState<string>('');

  useEffect(() => {
    (async () => {
      try {
        const authId = await getAuthId();
        if (authId) setUserId(authId);
      } catch {}
    })();
  }, []);

  useEffect(() => {
    if (!userId) return;
    let alive = true;
    // One initial fetch for the badge; after that the backend pushes
    // 'notification_created' (with the fresh unread count) over the socket,
    // so no polling interval is needed.
    unreadCount('user', userId).then((n) => { if (alive) setUnread(n); }).catch(() => {});
    let off: () => void = () => {};
    (async () => {
      // ensureSocket() is async — the listener must be registered only after
      // the socket exists, otherwise onNotificationCreated no-ops.
      await ensureSocket();
      if (!alive) return;
      off = onNotificationCreated((data) => {
        if (data.audience !== 'user' || String(data.recipient_id) !== userId) return;
        setUnread((u) => (typeof data.unread_count === 'number' ? data.unread_count : u + 1));
      });
    })();
    return () => { alive = false; off(); };
  }, [userId]);

  // Filter state
  const [filterVisible, setFilterVisible] = useState(false);
  const [minWage, setMinWage] = useState('');
  const [maxWage, setMaxWage] = useState('');
  const [maxDistance, setMaxDistance] = useState('');
  const [suggested, setSuggested] = useState<SearchHints>({});
  const [slot, setSlot] = useState<SearchHints>({});
  const [localOnly, setLocalOnly] = useState(false);
  const [minExperience, setMinExperience] = useState('');
  const [minRating, setMinRating] = useState('');
  const [minJobs, setMinJobs] = useState('');
  const [availability, setAvailability] = useState<AvailNow>(null);
  const [verifiedOnly, setVerifiedOnly] = useState(false);
  const [locationUnavailable, setLocationUnavailable] = useState(false);
  const [sortBy, setSortBy] = useState<SortKey[]>([]);
  const isSearching = searchQuery.trim().length > 0;

  useEffect(() => {
    // Debounce so typing in the search box doesn't fire a request per keystroke.
    const timer = setTimeout(() => {
      fetchWorkers();
    }, searchQuery ? 350 : 0);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchQuery, slot, minWage, maxWage, maxDistance, minExperience, minRating, minJobs, verifiedOnly, availability, sortBy]);

  // Focus-driven refresh: the bottom nav PUSHES screens and back pops them,
  // so this screen stays mounted while workers flip their availability — a
  // returning client would otherwise book from a stale list. The first focus
  // is skipped because the filter effect above already loads on mount.
  const focusedOnce = useRef(false);
  useFocusEffect(
    useCallback(() => {
      if (!focusedOnce.current) {
        focusedOnce.current = true;
        return;
      }
      failedLocAt.current = 0;
      fetchWorkers();
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []),
  );

  // Aborts the previous in-flight search so a slow stale response can't land
  // after (and clobber) a newer one.
  const fetchController = useRef<AbortController | null>(null);
  // Cached device/profile location for nearby search. Positive entries expire
  // after 5 minutes; failures cool down briefly so typing doesn't repeatedly
  // stall on denied/hanging geolocation prompts.
  const LOCATION_TTL_MS = 5 * 60 * 1000;
  const FAILED_LOC_TTL_MS = 30 * 1000;
  const cachedLoc = useRef<{ lat: number; lng: number; fetchedAt: number } | null>(null);
  const failedLocAt = useRef<number>(0);

  async function getDeviceLocation(): Promise<{ lat: number; lng: number } | null> {
    if (cachedLoc.current && Date.now() - cachedLoc.current.fetchedAt < LOCATION_TTL_MS) {
      return cachedLoc.current;
    }
    if (failedLocAt.current && Date.now() - failedLocAt.current < FAILED_LOC_TTL_MS) {
      return null;
    }
    try {
      let fresh: { lat: number; lng: number } | null = null;
      if (Platform.OS === 'web') {
        if (typeof navigator !== 'undefined' && navigator.geolocation) {
          fresh = await new Promise((resolve) => {
            navigator.geolocation.getCurrentPosition(
              (pos) => resolve({ lat: pos.coords.latitude, lng: pos.coords.longitude }),
              () => resolve(null),
              { enableHighAccuracy: false, timeout: 5000 },
            );
          });
        }
      } else {
        const { status } = await Location.requestForegroundPermissionsAsync();
        if (status === 'granted') {
          const pos = await Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.Balanced });
          fresh = { lat: pos.coords.latitude, lng: pos.coords.longitude };
        }
      }
      if (!fresh) {
        try {
          const auth = await getAuth();
          if (auth?.role === 'user' && auth.id) {
            const pRes = await authFetch(`/profiles/user/${auth.id}`);
            if (pRes?.ok) {
              const prof = await pRes.json();
              if (
                typeof prof?.latitude === 'number' &&
                Number.isFinite(prof.latitude) &&
                typeof prof?.longitude === 'number' &&
                Number.isFinite(prof.longitude)
              ) {
                fresh = { lat: prof.latitude, lng: prof.longitude };
              }
            }
            if (!fresh) {
              const extRes = await authFetch('/profiles/me');
              if (extRes?.ok) {
                const ext = await extRes.json();
                if (
                  typeof ext?.latitude === 'number' &&
                  Number.isFinite(ext.latitude) &&
                  typeof ext?.longitude === 'number' &&
                  Number.isFinite(ext.longitude)
                ) {
                  fresh = { lat: ext.latitude, lng: ext.longitude };
                }
              }
            }
          }
        } catch {}
      }
      if (fresh) {
        cachedLoc.current = { ...fresh, fetchedAt: Date.now() };
        failedLocAt.current = 0;
      } else {
        failedLocAt.current = Date.now();
      }
      return fresh;
    } catch {
      failedLocAt.current = Date.now();
      return null;
    }
  }

  async function fetchWorkers() {
    // Cancel any previous request before starting a new one.
    fetchController.current?.abort();
    const controller = new AbortController();
    fetchController.current = controller;

    setLoading(true);
    setLoadError('');
    try {
      const params = new URLSearchParams();
      const trimmedQuery = searchQuery.trim();
      const hasMaxDistance =
        maxDistance.trim() !== '' && !isNaN(Number(maxDistance)) && Number(maxDistance) >= 0;

      if (slot.date) params.append('requested_date', slot.date);
      if (slot.time) params.append('requested_time', slot.time);
      if (trimmedQuery) params.append('q', trimmedQuery);
      if (minWage && !isNaN(Number(minWage))) params.append('min_wage', minWage);
      if (maxWage && !isNaN(Number(maxWage))) params.append('max_wage', maxWage);
      if (minExperience && !isNaN(Number(minExperience))) params.append('min_experience', minExperience);
      if (minRating && !isNaN(Number(minRating))) params.append('min_rating', minRating);
      if (minJobs && !isNaN(Number(minJobs))) params.append('min_jobs', minJobs);
      // Only enforce verified_only and radius filtering when the user enables
      // them in Filters. Otherwise matching workers with missing coordinates
      // (shown honestly as "Distance N/A") or pending verification still appear
      // in English/Telugu text and voice searches, ranked by R2.1 score.
      if (verifiedOnly) params.append('verified_only', 'true');
      if (availability) params.append('availability', availability);

      const loc = await getDeviceLocation();
      if (controller.signal.aborted) return;
      setLocationUnavailable(!loc);
      if (loc) {
        params.append('lat', String(loc.lat));
        params.append('lng', String(loc.lng));
        if (hasMaxDistance) {
          params.append('radius', maxDistance.trim());
        } else {
          // Compute distance_km for workers that have coordinates without
          // hiding workers with NULL coords or beyond the default 10 km radius.
          params.append('filter_by_radius', 'false');
        }
      }

      // Preserve explicit user-selected sorting; otherwise leave sort_by unset
      // so the backend applies R2.1 composite matching and R2.3 exploration.
      if (sortBy.length > 0) params.append('sort_by', sortBy.join(','));

      const data = await expectJson<WorkerResponse[]>(
        await authFetch(`/workers/smart-match?${params.toString()}`, { signal: controller.signal }),
        'Could not load workers',
      );
      if (controller.signal.aborted) return;
      setWorkers(Array.isArray(data) ? data : []);
    } catch (e: any) {
      if (controller.signal.aborted) return;
      console.warn('Failed to fetch workers', e);
      // Distinguish a backend/network failure from genuinely zero results —
      // an empty list and a dead server must not render the same UI.
      setLoadError('Could not load workers. Check your connection and try again.');
    } finally {
      // Only clear loading if this is still the active request.
      if (fetchController.current === controller) setLoading(false);
    }
  }

  const filteredWorkers = workers;

  function onPressWorker(w: WorkerResponse) {
    router.push({ pathname: '/worker_info', params: { id: String(w.id) } });
  }

  function cleanQuery(s: string): string {
    return s
      .trim()
      .replace(/[.,!?;:'"।॥]+$/g, '')   // trailing English/Indic punctuation
      .replace(/^(i need|i want|find me|find|show me|show|get me|please|can you|could you)\s+(a |an |some )?/gi, '')
      .replace(/\s+to\s+(fix|repair|help with|work on)\s+/gi, ' ')
      .trim();
  }

  const aiExtractTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const revision = useRef(0);
  const cache = useRef(new Map<string, string>());
  const calls = useRef<number[]>([]);

  function editQuery(text: string) {
    revision.current++;
    if (aiExtractTimer.current) clearTimeout(aiExtractTimer.current);
    setSearchQuery(text);
    setSuggested({});
    setLocalOnly(false);
  }

  async function refineQueryWithAI(text: string, id: number) {
    const key = text.trim().toLowerCase();
    if (!/\p{L}/u.test(key) || id !== revision.current) return;
    const cached = cache.current.get(key);
    if (cached) return setSearchQuery(cached);
    const now = Date.now();
    calls.current = calls.current.filter(t => now - t < 60000);
    if (calls.current.length >= 6) return setLocalOnly(true);
    calls.current.push(now);
    const options = domainOptions(workers.map(w => w.skill ?? ''));
    try {
      const result = await aiExtract(text.trim(),
        '{ "domain": one of ' + [...options.values()].join(', ') + ' or null if ambiguous or irrelevant }');
      if (id !== revision.current) return;
      const domain = options.get(String(result?.domain ?? '').trim().toLowerCase());
      if (!domain) return setLocalOnly(true);
      if (cache.current.size >= 30) cache.current.clear();
      cache.current.set(key, domain);
      setSearchQuery(domain);
    } catch {
      if (id === revision.current) setLocalOnly(true);
    }
  }

  function scheduleAiRefine(text: string) {
    editQuery(cleanQuery(text));
    setSuggested(parseHints(text));
    const id = revision.current;
    aiExtractTimer.current = setTimeout(() => {
      aiExtractTimer.current = null;
      void refineQueryWithAI(text, id);
    }, 600);
  }

  const sttRef = useRef<{ stop: () => void; result: Promise<string> } | null>(null);

  // Stop any in-progress voice capture and abort pending searches if the
  // screen unmounts, so the mic doesn't stay open in the background.
  useEffect(() => {
    const currentSearch = revision;
    return () => {
      currentSearch.current++;
      try { sttRef.current?.stop(); } catch {}
      fetchController.current?.abort();
      if (aiExtractTimer.current) clearTimeout(aiExtractTimer.current);
    };
  }, []);

  async function startVoiceSearch() {
    // Toggle: if already listening, stop and process.
    if (sttRef.current) {
      sttRef.current.stop();
      return;
    }
    try {
      const sttLangMap: Record<string, LangCode> = {
        te: 'te-IN',
        hi: 'hi-IN',
        ta: 'ta-IN',
        kn: 'kn-IN',
        en: 'en-IN',
      };
      const sttLang: LangCode = sttLangMap[lang] ?? 'auto';
      const ctrl = webSTTControlled(sttLang, { silenceMs: 4000 });
      sttRef.current = ctrl;
      setListening(true);
      // Native: hard cap at 15s so the mic doesn't stay open forever.
      const autoStop = Platform.OS !== 'web' ? setTimeout(() => { try { ctrl.stop(); } catch {} }, 15000) : null;
      const captureRevision = revision.current;
      const raw = await ctrl.result;
      if (autoStop) clearTimeout(autoStop);
      sttRef.current = null;
      setListening(false);
      if (captureRevision !== revision.current) return;
      if (!raw || !raw.trim()) {
        Alert.alert(ui("Voice search"), ui("No speech detected. Speak clearly into the mic, then tap again to stop."));
        return;
      }
      scheduleAiRefine(raw);
    } catch (e: any) {
      sttRef.current = null;
      setListening(false);
      Alert.alert(ui("Voice search"), localError(e?.message || 'Could not capture voice'));
    }
  }

  function clearFilters() {
    setSuggested({});
    setSlot({});
    setMinWage('');
    setMaxWage('');
    setMaxDistance('');
    setMinExperience('');
    setMinRating('');
    setMinJobs('');
    setAvailability(null);
    setVerifiedOnly(false);
    setSortBy([]);
  }

  const renderWorker = ({ item }: { item: WorkerResponse }) => {
    const hasServicePrice =
      typeof item.service_price === 'number' && Number.isFinite(item.service_price);
    const hasBaseRate =
      typeof item.hourly_rate === 'number' && Number.isFinite(item.hourly_rate) && item.hourly_rate > 0;
    const hasDistance =
      typeof item.distance_km === 'number' && Number.isFinite(item.distance_km);
    const hasRating =
      typeof item.rating === 'number' && Number.isFinite(item.rating) && item.rating > 0;
    const priceLabel = hasServicePrice
      ? `₹${item.service_price}`
      : hasBaseRate
        ? `₹${item.hourly_rate}`
        : '—';

    const fairnessLabel = formatPriceFairness(item.price_fairness, false, ui);
    const fairnessTone = item.price_fairness?.price_fairness;

    return (
      <View style={styles.workerCard}>
        <Avatar uri={item.profile_image} name={item.full_name} size={60} style={styles.workerAvatar} />
        <View style={styles.workerInfo}>
          <View style={styles.nameRow}>
            <Text style={styles.workerName}>{item.full_name}</Text>
            {isSearching && item.verified ? (
              <View style={styles.verifiedBadge}>
                <Ionicons name="shield-checkmark" size={11} color="#059669" />
                <Text style={styles.verifiedText}>{ui("Verified")}</Text>
              </View>
            ) : null}
            {item.is_new_worker ? (
              <View style={styles.newWorkerBadge}>
                <Text style={styles.newWorkerText}>{ui("New Worker")}</Text>
              </View>
            ) : null}
          </View>
          <Text style={styles.workerDomain}>{(item.skill && serviceName(item.skill)) || ui("General Worker")}</Text>
          <View style={styles.metaRow}>
            <Text style={styles.workerRating}>
              {item.review_count === 0 || !hasRating
                ? ui("No ratings")
                : `⭐ ${item.rating!.toFixed(1)}`}
            </Text>
            <Text style={styles.workerWage}>{priceLabel}</Text>
            {hasDistance ? (
              <Text style={styles.workerDistance}>📍 {item.distance_km!.toFixed(1)} {ui("km")}</Text>
            ) : (
              <Text style={styles.workerDistanceMuted}>{ui("Distance N/A")}</Text>
            )}
          </View>
          {item.availability != null && <Listen text={[
            ui('Worker'), priceLabel,
            item.availability && item.current_status !== 'offline' ? ui('Available') : ui('Worker unavailable'),
            item.verified ? ui('Verified') : ui('Not verified'),
            hasDistance ? ui('{distance} km', {distance:item.distance_km!.toFixed(1)}) : ''
          ].join('. ')} />}
          {fairnessLabel ? (
            <Text
              style={[
                styles.fairnessText,
                fairnessTone === 'below_average' && styles.fairnessBelow,
                fairnessTone === 'near_average' && styles.fairnessNear,
                fairnessTone === 'above_average' && styles.fairnessAbove,
              ]}
            >
              {fairnessLabel}
            </Text>
          ) : null}
        </View>
        <TouchableOpacity accessibilityRole="button" style={styles.moreBtn} onPress={() => onPressWorker(item)}>
          <Text style={styles.moreBtnText}>{ui("More")}</Text>
        </TouchableOpacity>
      </View>
    );
  };

  const SortChip = ({ k, label }: { k: SortKey; label: string }) => {
    const active = sortBy.includes(k);
    return (
    <TouchableOpacity accessibilityRole="button"
      style={[styles.chip, active && styles.chipActive]}
      onPress={() => setSortBy(active ? sortBy.filter((s) => s !== k) : [...sortBy, k])}
    >
      <Text style={[styles.chipText, active && styles.chipTextActive]}>
        {active ? `${sortBy.indexOf(k) + 1}. ` : ''}{label}
      </Text>
    </TouchableOpacity>
    );
  };

  return (
    <View style={styles.screen}>
      <Stack.Screen options={{ headerShown: false }} />
      <View style={styles.frame}>
        <View style={styles.topBar}>
          <View style={styles.searchBox}>
            <Ionicons name="search" size={16} color="#999" style={styles.searchIcon} />
            <TextInput
              style={styles.searchInput}
              accessibilityLabel={t('home.searchPlaceholder')} placeholder={t('home.searchPlaceholder')}
              placeholderTextColor="#999"
              value={searchQuery}
              onChangeText={editQuery}
              onSubmitEditing={() => {
                const raw = searchQuery;
                if (!raw.trim()) return;
                scheduleAiRefine(raw);
              }}
              returnKeyType="search"
            />
            <TouchableOpacity accessibilityRole="button" onPress={startVoiceSearch} style={styles.micBtn} accessibilityLabel={ui("Search by voice")}>
              <Ionicons
                name={listening ? 'mic' : 'mic-outline'}
                size={18}
                color={listening ? '#FF6B6B' : "#6F42C1"}
              />
            </TouchableOpacity>
          </View>
          <TouchableOpacity accessibilityRole="button" style={styles.filterBtn} onPress={() => setFilterVisible(true)} activeOpacity={0.85} accessibilityLabel={ui("Open filters")}>
            <Ionicons name="options" size={18} color="#fff" />
          </TouchableOpacity>
          <TouchableOpacity accessibilityRole="button" accessibilityLabel={ui("Open notifications")}
            style={styles.bellBtn}
            onPress={() => router.push('/notifications')}
            activeOpacity={0.85}
          >
            <Ionicons name="notifications-outline" size={18} color="#fff" />
            {unread > 0 && (
              <View style={styles.bellBadge}>
                <Text style={styles.bellBadgeText}>{unread > 9 ? '9+' : unread}</Text>
              </View>
            )}
          </TouchableOpacity>
        </View>

        {localOnly && <Text accessibilityLiveRegion="polite" style={{color:'#45376a'}}>
          {lang === 'te' ? 'మీ పదాలతో వెతుకుతున్నాం' : lang === 'hi' ? 'आपके शब्दों से खोज रहे हैं' : 'Searching with your own words'}
        </Text>}
        {Object.keys(suggested).length > 0 && (
          <TouchableOpacity accessibilityRole="button" style={{paddingVertical:12}} onPress={() => {
            if (suggested.budget) setMaxWage(suggested.budget);
            if (suggested.radius) setMaxDistance(suggested.radius);
            if (suggested.date || suggested.time) setSlot({date:suggested.date, time:suggested.time});
            setSuggested({});
          }}>
            <Text style={{color:'#503399',fontWeight:'700'}}>
              {[lang === 'te' ? 'వర్తింపజేయి' : lang === 'hi' ? 'लागू करें' : 'Apply',
                suggested.budget && '≤ ₹'+suggested.budget, suggested.radius && '≤ '+suggested.radius+' '+ui('km'),
                suggested.date, suggested.time].filter(Boolean).join(' · ')}
            </Text>
          </TouchableOpacity>
        )}
        {(slot.date || slot.time) && <TouchableOpacity accessibilityRole="button" style={{paddingVertical:12}} onPress={() => setSlot({})}>
          <Text style={{color:'#503399'}}>{[slot.date,slot.time,ui('Clear')].filter(Boolean).join(' · ')}</Text>
        </TouchableOpacity>}
        <View style={styles.logoSection}>
          <Text style={styles.logo}>WorkMithra</Text>
        </View>

        <Text accessibilityRole="header" style={styles.workersTitle}>{ui("Available Workers")}</Text>
        {!loading && <View style={{flexDirection:'row', alignItems:'center', justifyContent:'space-between', marginBottom:8}}>
          <Text accessibilityLiveRegion="polite" style={{flex:1,color:'#45376a'}}>
            {!loadError && ui("Workers found: {count}", {count:filteredWorkers.length})}
          </Text>
          <Listen text={loadError ? ui(loadError) : ui("Workers found: {count}", {count:filteredWorkers.length})}/>
        </View>}

        {locationUnavailable && !loading && !loadError ? (
          <View style={styles.locationHintRow}>
            <Ionicons name="location-outline" size={13} color="#92400e" />
            <Text style={styles.locationHintText}>{ui("Location unavailable — distance hidden")}</Text>
            <TouchableOpacity accessibilityRole="button"
              accessibilityLabel={ui("Retry location")}
              onPress={() => {
                failedLocAt.current = 0;
                void fetchWorkers();
              }}
            >
              <Text style={styles.locationRetryText}>{ui("Retry")}</Text>
            </TouchableOpacity>
          </View>
        ) : null}

        {loading ? (
          <ActivityIndicator size="large" color="#6F42C1" style={{ marginTop: 20 }} />
        ) : loadError ? (
          <View style={{ alignItems: 'center', marginTop: 20 }}>
            <Text style={[styles.noResults, { color: '#b91c1c' }]}>{ui(loadError)}</Text>
            <TouchableOpacity accessibilityRole="button"
              accessibilityLabel={ui("Retry loading workers")}
              onPress={() => {
                setLoadError('');
                failedLocAt.current = 0;
                void fetchWorkers();
              }}
              style={{ marginTop: 10, paddingHorizontal: 16, paddingVertical: 8, borderRadius: 8, backgroundColor: '#6F42C1' }}
            >
              <Text style={{ color: '#fff', fontWeight: '700' }}>{ui("Retry")}</Text>
            </TouchableOpacity>
          </View>
        ) : filteredWorkers.length === 0 ? (
          <Text style={styles.noResults}>{ui("No workers found")}</Text>
        ) : (
          <FlatList
            data={filteredWorkers}
            keyExtractor={(i) => String(i.id)}
            renderItem={renderWorker}
            contentContainerStyle={styles.list}
          />
        )}
      </View>

      <FrameModal visible={filterVisible} animationType="slide" onRequestClose={() => setFilterVisible(false)}>
        <View style={styles.modalOverlay}>
          <View style={[styles.modalCard, { paddingBottom: 16 + insets.bottom, height: '85%' }]}>
            <View style={styles.modalHeader}>
              <Text style={styles.modalTitle}>{ui("Filters")}</Text>
              <TouchableOpacity accessibilityRole="button" onPress={() => setFilterVisible(false)}>
                <Ionicons name="close" size={24} color="#333" />
              </TouchableOpacity>
            </View>

            <ScrollView style={{ flex: 1 }} contentContainerStyle={{ paddingBottom: 12 }} showsVerticalScrollIndicator={false}>
              <Text style={styles.fieldLabel}>{ui("Availability")}</Text>
              <View style={styles.chipsWrap}>
                <TouchableOpacity accessibilityRole="button" style={[styles.chip, availability === 'now' && styles.chipActive]} onPress={() => setAvailability(availability === 'now' ? null : 'now')}>
                  <Text style={[styles.chipText, availability === 'now' && styles.chipTextActive]}>{ui("Available now")}</Text>
                </TouchableOpacity>
                <TouchableOpacity accessibilityRole="button" style={[styles.chip, availability === 'today' && styles.chipActive]} onPress={() => setAvailability(availability === 'today' ? null : 'today')}>
                  <Text style={[styles.chipText, availability === 'today' && styles.chipTextActive]}>{ui("Today")}</Text>
                </TouchableOpacity>
                <TouchableOpacity accessibilityRole="button" style={[styles.chip, verifiedOnly && styles.chipActive]} onPress={() => setVerifiedOnly((v) => !v)}>
                  <Text style={[styles.chipText, verifiedOnly && styles.chipTextActive]}>{ui("✓ Verified only")}</Text>
                </TouchableOpacity>
              </View>

              <Text style={styles.fieldLabel}>{ui("Price range (₹)")}</Text>
              <View style={styles.row}>
                <TextInput
                  style={[styles.input, { flex: 1, marginRight: 8 }]}
                  accessibilityLabel={ui("Min")} placeholder={ui("Min")}
                  placeholderTextColor="#999"
                  keyboardType="numeric"
                  value={minWage}
                  onChangeText={setMinWage}
                />
                <TextInput
                  style={[styles.input, { flex: 1 }]}
                  accessibilityLabel={ui("Max")} placeholder={ui("Max")}
                  placeholderTextColor="#999"
                  keyboardType="numeric"
                  value={maxWage}
                  onChangeText={setMaxWage}
                />
              </View>

              <View style={styles.row}>
                <View style={{ flex: 1, marginRight: 8 }}>
                  <Text style={styles.fieldLabel}>{ui("Distance (km)")}</Text>
                  <TextInput
                    style={styles.input}
                    accessibilityLabel={ui("e.g. 5")} placeholder={ui("e.g. 5")}
                    placeholderTextColor="#999"
                    keyboardType="numeric"
                    value={maxDistance}
                    onChangeText={setMaxDistance}
                  />
                </View>
                <View style={{ flex: 1 }}>
                  <Text style={styles.fieldLabel}>{ui("Min experience (yrs)")}</Text>
                  <TextInput
                    style={styles.input}
                    accessibilityLabel={ui("e.g. 2")} placeholder={ui("e.g. 2")}
                    placeholderTextColor="#999"
                    keyboardType="numeric"
                    value={minExperience}
                    onChangeText={setMinExperience}
                  />
                </View>
              </View>

              <View style={styles.row}>
                <View style={{ flex: 1, marginRight: 8 }}>
                  <Text style={styles.fieldLabel}>{ui("Min rating")}</Text>
                  <TextInput
                    style={styles.input}
                    accessibilityLabel={ui("e.g. 4.0")} placeholder={ui("e.g. 4.0")}
                    placeholderTextColor="#999"
                    keyboardType="numeric"
                    value={minRating}
                    onChangeText={setMinRating}
                  />
                </View>
                <View style={{ flex: 1 }}>
                  <Text style={styles.fieldLabel}>{ui("Min completed jobs")}</Text>
                  <TextInput
                    style={styles.input}
                    accessibilityLabel={ui("e.g. 10")} placeholder={ui("e.g. 10")}
                    placeholderTextColor="#999"
                    keyboardType="numeric"
                    value={minJobs}
                    onChangeText={setMinJobs}
                  />
                </View>
              </View>

              <Text style={styles.fieldLabel}>{ui("Sort by")}</Text>
              <View style={styles.chipsWrap}>
                <SortChip k="rating" label={ui("⭐ Rating")} />
                <SortChip k="location" label={ui("📍 Nearest")} />
                <SortChip k="wage_asc" label={ui("₹ Low → High")} />
                <SortChip k="wage_desc" label={ui("₹ High → Low")} />
                <SortChip k="experience" label={ui("🧰 Experience")} />
                <SortChip k="jobs" label={ui("🔥 Most active")} />
              </View>
            </ScrollView>

            <View style={[styles.row, { marginTop: 12 }]}>
              <TouchableOpacity accessibilityRole="button" style={[styles.modalBtn, styles.clearBtn]} onPress={clearFilters}>
                <Text style={styles.clearBtnText}>{ui("Clear")}</Text>
              </TouchableOpacity>
              <TouchableOpacity accessibilityRole="button" style={[styles.modalBtn, styles.applyModalBtn]} onPress={() => setFilterVisible(false)}>
                <Text style={styles.applyModalBtnText}>{ui("Apply")}</Text>
              </TouchableOpacity>
            </View>
          </View>
        </View>
      </FrameModal>

      <BottomNav currentRoute="home" />
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: '#fff' },
  frame: { flex: 1, width: '100%', alignSelf: 'stretch', backgroundColor: '#fff', paddingHorizontal: 16, paddingTop: 12 },
  topBar: { flexDirection: 'row', alignItems: 'center', gap: 8, marginBottom: 16 },
  searchBox: { flex: 1, flexDirection: 'row', alignItems: 'center', backgroundColor: '#f0f0f0', paddingHorizontal: 12, borderRadius: 12, height: 42 },
  searchIcon: { marginRight: 8 },
  searchInput: { flex: 1, fontSize: 13, color: '#333' },
  micBtn: { paddingHorizontal: 6, paddingVertical: 4, marginLeft: 4 },
  filterBtn: { width: 38, height: 38, borderRadius: 19, backgroundColor: '#6F42C1', justifyContent: 'center', alignItems: 'center' },
  bellBtn: { width: 38, height: 38, borderRadius: 19, backgroundColor: '#FF6B6B', justifyContent: 'center', alignItems: 'center' },
  bellBadge: { position: 'absolute', top: -2, right: -2, minWidth: 16, height: 16, borderRadius: 8, backgroundColor: '#fff', borderWidth: 1, borderColor: '#FF6B6B', paddingHorizontal: 3, justifyContent: 'center', alignItems: 'center' },
  bellBadgeText: { fontSize: 9, fontWeight: '800', color: '#FF6B6B' },
  logoSection: { alignItems: 'center', paddingVertical: 12 },
  logo: { fontSize: 24, fontWeight: '900', color: '#6F42C1', letterSpacing: 0.5 },
  workersTitle: { fontSize: 15, fontWeight: '800', color: '#333', marginBottom: 12 },
  noResults: { fontSize: 13, color: '#999', textAlign: 'center', marginTop: 24 },
  list: { paddingBottom: 100 },
  workerCard: { flexDirection: 'row', backgroundColor: '#fff', paddingVertical: 11, paddingHorizontal: 11, marginBottom: 11, borderRadius: 11, borderWidth: 1, borderColor: '#e9ecef', alignItems: 'center' },
  workerAvatar: { width: 55, height: 55, borderRadius: 27, marginRight: 11, backgroundColor: '#e9ecef' },
  workerInfo: { flex: 1 },
  nameRow: { flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: 6 },
  workerName: { fontSize: 13, fontWeight: '800', color: '#333' },
  verifiedBadge: { flexDirection: 'row', alignItems: 'center', gap: 2, backgroundColor: '#dcfce7', paddingHorizontal: 6, paddingVertical: 1, borderRadius: 10 },
  verifiedText: { fontSize: 10, fontWeight: '700', color: '#059669' },
  newWorkerBadge: { backgroundColor: '#ede9fe', paddingHorizontal: 6, paddingVertical: 1, borderRadius: 10 },
  newWorkerText: { fontSize: 10, fontWeight: '700', color: '#6F42C1' },
  workerDomain: { fontSize: 11, color: '#666', marginTop: 2 },
  metaRow: { flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', marginTop: 4, gap: 10 },
  workerRating: { fontSize: 11, color: '#FFB800', fontWeight: '700' },
  workerWage: { fontSize: 11, color: '#047857', fontWeight: '700' },
  workerDistance: { fontSize: 11, color: '#6F42C1', fontWeight: '700' },
  workerDistanceMuted: { fontSize: 11, color: '#616775', fontWeight: '600' },
  fairnessText: { fontSize: 10, color: '#6b7280', fontWeight: '600', marginTop: 3 },
  fairnessBelow: { color: '#047857' },
  fairnessNear: { color: '#4b5563' },
  fairnessAbove: { color: '#92400e' },
  locationHintRow: { flexDirection: 'row', alignItems: 'center', gap: 6, backgroundColor: '#fffbeb', borderRadius: 8, paddingHorizontal: 10, paddingVertical: 6, marginBottom: 10, borderWidth: 1, borderColor: '#fde68a' },
  locationHintText: { flex: 1, fontSize: 11, color: '#92400e' },
  locationRetryText: { fontSize: 11, fontWeight: '700', color: '#6F42C1' },
  moreBtn: { minHeight: 44, justifyContent: 'center', backgroundColor: '#6F42C1', paddingHorizontal: 11, paddingVertical: 5, borderRadius: 7 },
  moreBtnText: { color: '#fff', fontSize: 11, fontWeight: '700' },
  modalOverlay: { flex: 1, backgroundColor: 'rgba(0,0,0,0.5)', justifyContent: 'flex-end', alignItems: 'center' },
  modalCard: { width: '100%', alignSelf: 'stretch', backgroundColor: '#fff', borderTopLeftRadius: 20, borderTopRightRadius: 20, paddingHorizontal: 16, paddingTop: 14 },
  modalHeader: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 },
  modalTitle: { fontSize: 18, fontWeight: '800', color: '#333' },
  fieldLabel: { fontSize: 12, fontWeight: '700', color: '#333', marginTop: 12, marginBottom: 6 },
  input: { backgroundColor: '#f5f5f5', borderRadius: 8, paddingHorizontal: 12, paddingVertical: 10, fontSize: 13, color: '#333' },
  row: { flexDirection: 'row' },
  chipsWrap: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 4 },
  chip: { paddingHorizontal: 12, paddingVertical: 6, borderRadius: 14, backgroundColor: '#f0f0f0' },
  chipActive: { backgroundColor: '#6F42C1' },
  chipText: { fontSize: 11, fontWeight: '600', color: '#333' },
  chipTextActive: { color: '#fff' },
  modalBtn: { flex: 1, paddingVertical: 12, borderRadius: 10, alignItems: 'center' },
  clearBtn: { backgroundColor: '#f0f0f0', marginRight: 8 },
  clearBtnText: { color: '#333', fontWeight: '700' },
  applyModalBtn: { backgroundColor: '#6F42C1' },
  applyModalBtnText: { color: '#fff', fontWeight: '800' },
});
