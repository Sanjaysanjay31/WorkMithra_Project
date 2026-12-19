import React from 'react';
import { fireEvent, render } from '@testing-library/react-native';
import * as Location from 'expo-location';
import WorkerInfo from '../app/worker_info';
import { authFetch } from '@/lib/api';
import { storage } from '@/lib/storage';

// Hoisted above the jest.mock factories below — parameters for the current
// screen, read by the mocked useLocalSearchParams.
const mockParams: Record<string, string> = { id: '1' };

jest.mock('expo-router', () => ({
  usePathname: () => '/',
  useFocusEffect: (cb: any) => { jest.requireActual<typeof import('react')>('react').useEffect(cb); },
  useRouter: () => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn() }),
  Stack: { Screen: () => null },
  useLocalSearchParams: () => mockParams,
}));
jest.mock('@/lib/storage', () => ({
  storage: { get: jest.fn(), set: jest.fn(), remove: jest.fn() }
}));
jest.mock('@/lib/api', () => ({
  authFetch: jest.fn(),
  readApiError: jest.fn(),
}));
jest.mock('@/lib/availability', () => ({
  listAvailability: jest.fn().mockResolvedValue([]),
}));
jest.mock('@/lib/socket', () => ({
  ensureSocket: jest.fn(),
}));
jest.mock('expo-location', () => ({
  Accuracy: { Balanced: 3 },
  requestForegroundPermissionsAsync: jest.fn(),
  getCurrentPositionAsync: jest.fn(),
}));

function okResponse(json: unknown) {
  return { ok: true, status: 200, json: async () => json };
}

function seedResponses() {
  (authFetch as jest.Mock).mockImplementation(async (url: string) => {
    if (url.startsWith('/workers/')) {
      return okResponse({
        id: 1,
        full_name: 'Kanjit Sanjay',
        skill: 'Plumbing',
        rating: 4.5,
        phone: '+91 9999999999',
        profile_image: null,
        city: 'Hyderabad',
      });
    }
    // A job in `payment_proof_submitted` is NOT in job-history — only
    // completed jobs appear there. Empty history is what reproduces the bug:
    // the deep-linked booking must be injected or the review form never opens.
    if (url.startsWith('/job-history/')) return okResponse([]);
    if (url.startsWith('/reviews/')) return okResponse([]);
    return okResponse({});
  });
}

describe('WorkerInfo component', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockParams.id = '1';
    delete mockParams.tab;
    delete mockParams.booking;
    (storage.get as jest.Mock).mockResolvedValue(null);
    seedResponses();
  });

  it('should render correctly', () => {
    const { toJSON } = render(<WorkerInfo />);
    expect(toJSON()).toBeDefined();
  });

  it('opens the review form for a deep-linked payment_proof_submitted booking even when job-history is empty', async () => {
    mockParams.tab = 'reviews';
    mockParams.booking = '99';
    const { findByText, queryByText } = render(<WorkerInfo />);

    // The synthetic reviewable row was injected, so the review form (stars,
    // text box, submit button) shows for the deep-linked booking…
    expect(await findByText(/Submit Review/)).toBeTruthy();
    // …and the "after a completed job" empty state must NOT be shown.
    expect(queryByText(/after a completed job/)).toBeNull();
  });

  it('shows the empty-state note on the reviews tab when there is nothing reviewable', async () => {
    mockParams.tab = 'reviews';
    const { findByText } = render(<WorkerInfo />);
    expect(await findByText(/after a completed job/)).toBeTruthy();
  });

  it('shows distance on Worker Details profile tab and hides Verified status when locations are available', async () => {
    (Location.requestForegroundPermissionsAsync as jest.Mock).mockResolvedValue({ status: 'granted' });
    (Location.getCurrentPositionAsync as jest.Mock).mockResolvedValue({
      coords: { latitude: 17.385, longitude: 78.4867 },
    });
    (authFetch as jest.Mock).mockImplementation(async (url: string) => {
      if (url.startsWith('/workers/1?lat=')) {
        return okResponse({
          id: 1,
          full_name: 'Kanjit Sanjay',
          skill: 'Plumbing',
          rating: 4.5,
          aadhaar_verified: true,
          latitude: null,
          longitude: null,
          distance_km: 1.75,
          city: 'Hyderabad',
        });
      }
      if (url.startsWith('/workers/')) {
        return okResponse({
          id: 1,
          full_name: 'Kanjit Sanjay',
          skill: 'Plumbing',
          rating: 4.5,
          aadhaar_verified: true,
          latitude: null,
          longitude: null,
          city: 'Hyderabad',
        });
      }
      if (url.startsWith('/job-history/')) return okResponse([]);
      if (url.startsWith('/reviews/')) return okResponse([]);
      return okResponse({});
    });

    const { findByText, queryByText } = render(<WorkerInfo />);
    expect(await findByText('1.8 km')).toBeTruthy();
    expect(queryByText(/Verified/i)).toBeNull();
    expect(queryByText(/Aadhaar/i)).toBeNull();
  });

  it('allows submitting a star-only customer review without written text', async () => {
    mockParams.tab = 'reviews';
    mockParams.booking = '99';
    const { findByText } = render(<WorkerInfo />);
    fireEvent.press(await findByText('Submit Review'));

    expect((authFetch as jest.Mock).mock.calls.some(([url, opts]) =>
      url === '/reviews/' &&
      opts?.method === 'POST' &&
      opts?.json?.worker_id === 1 &&
      opts?.json?.booking_id === 99 &&
      opts?.json?.rating === 5 &&
      opts?.json?.review_text === undefined,
    )).toBe(true);
  });

  it('leaves distance blank on profile and map tabs when location is unavailable', async () => {
    (Location.requestForegroundPermissionsAsync as jest.Mock).mockResolvedValue({ status: 'denied' });
    (authFetch as jest.Mock).mockImplementation(async (url: string) => {
      if (url.startsWith('/workers/')) {
        return okResponse({
          id: 1,
          full_name: 'Kanjit Sanjay',
          skill: 'Plumbing',
          rating: 4.5,
          latitude: null,
          longitude: null,
          distance_km: null,
          city: 'Hyderabad',
        });
      }
      if (url.startsWith('/job-history/')) return okResponse([]);
      if (url.startsWith('/reviews/')) return okResponse([]);
      return okResponse({});
    });

    const { findAllByText, findByText, queryByText } = render(<WorkerInfo />);
    expect(await findByText('Distance')).toBeTruthy();
    expect(queryByText(/km/)).toBeNull();

    fireEvent.press(await findByText('Map'));
    expect(await findByText('Route to worker')).toBeTruthy();
    expect(queryByText(/km/)).toBeNull();
    expect(queryByText('0 km')).toBeNull();
    expect(queryByText('0.0 km')).toBeNull();
    // Only the "You" coordinate row may say "Location unavailable"; the Distance value must be blank.
    expect(await findAllByText('Location unavailable')).toHaveLength(1);
  });

  it('shows server-computed distance on the map tab without exposed worker coordinates', async () => {
    (Location.requestForegroundPermissionsAsync as jest.Mock).mockResolvedValue({ status: 'granted' });
    (Location.getCurrentPositionAsync as jest.Mock).mockResolvedValue({
      coords: { latitude: 17.385, longitude: 78.4867 },
    });
    (authFetch as jest.Mock).mockImplementation(async (url: string) => {
      if (url.startsWith('/workers/1?lat=')) {
        return okResponse({
          id: 1,
          full_name: 'Kanjit Sanjay',
          skill: 'Plumbing',
          rating: 4.5,
          latitude: null,
          longitude: null,
          distance_km: 1.75,
          city: 'Hyderabad',
        });
      }
      if (url.startsWith('/workers/')) {
        return okResponse({
          id: 1,
          full_name: 'Kanjit Sanjay',
          skill: 'Plumbing',
          rating: 4.5,
          latitude: null,
          longitude: null,
          city: 'Hyderabad',
        });
      }
      if (url.startsWith('/job-history/')) return okResponse([]);
      if (url.startsWith('/reviews/')) return okResponse([]);
      return okResponse({});
    });

    const { findByText } = render(<WorkerInfo />);
    fireEvent.press(await findByText('Map'));
    expect(await findByText('1.8 km')).toBeTruthy();
  });

  it('shows New Worker badge and neutral price comparison on Worker Details when provided', async () => {
    (Location.requestForegroundPermissionsAsync as jest.Mock).mockResolvedValue({ status: 'denied' });
    (authFetch as jest.Mock).mockImplementation(async (url: string) => {
      if (url.startsWith('/workers/')) {
        return okResponse({
          id: 1,
          full_name: 'Kanjit Sanjay',
          skill: 'Plumbing',
          rating: 0,
          review_count: 0,
          hourly_rate: 500,
          city: 'Hyderabad',
          is_new_worker: true,
          price_fairness: {
            worker_price: 500,
            area_average_price: 380,
            price_difference_percent: 31.58,
            price_fairness: 'above_average',
            comparable_count: 5,
            price_unit: 'hourly',
          },
        });
      }
      if (url.startsWith('/job-history/')) return okResponse([]);
      if (url.startsWith('/reviews/')) return okResponse([]);
      return okResponse({});
    });

    const { findByText } = render(<WorkerInfo />);
    expect(await findByText('New Worker')).toBeTruthy();
    expect(await findByText('Price Comparison')).toBeTruthy();
    expect(await findByText('₹500 — 31.58% above local average')).toBeTruthy();
  });
});
