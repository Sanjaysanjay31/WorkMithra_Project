import { aiExtract, webSTTControlled } from '@/lib/ai';
import React from 'react';
import { fireEvent, render, waitFor } from '@testing-library/react-native';
import * as Location from 'expo-location';
import HomePage from '../app/homePage';
import { authFetch, getAuth, getAuthId } from '@/lib/api';

jest.mock('@/lib/ai', () => ({aiExtract: jest.fn(), webSTTControlled: jest.fn()}));
const mockPush = jest.fn();

jest.mock('expo-router', () => ({
  usePathname: () => '/',
  useFocusEffect: (cb: any) => { jest.requireActual<typeof import('react')>('react').useEffect(cb, []); },
  useRouter: () => ({ push: mockPush, replace: jest.fn(), back: jest.fn() }),
  Stack: { Screen: () => null },
  useLocalSearchParams: () => ({ id: '1' }),
}));
jest.mock('expo-location', () => ({
  Accuracy: { Balanced: 3 },
  requestForegroundPermissionsAsync: jest.fn(),
  getCurrentPositionAsync: jest.fn(),
}));
jest.mock('@/lib/storage', () => ({
  storage: { get: jest.fn(), set: jest.fn(), remove: jest.fn() }
}));
jest.mock('@/lib/api', () => ({
  authFetch: jest.fn(),
  expectJson: async (res: any, msg = 'Request failed') => {
    if (!res.ok) throw new Error(msg);
    return res.json();
  },
  getAuth: jest.fn(),
  getAuthId: jest.fn(),
}));
jest.mock('@/lib/notifications', () => ({
  unreadCount: jest.fn().mockResolvedValue(0),
}));
jest.mock('@/lib/socket', () => ({
  ensureSocket: jest.fn().mockResolvedValue(undefined),
  onNotificationCreated: jest.fn(() => () => {}),
}));

function okResponse(json: unknown) {
  return { ok: true, status: 200, json: async () => json };
}

describe('HomePage component', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    (getAuthId as jest.Mock).mockResolvedValue('7');
    (getAuth as jest.Mock).mockResolvedValue({ id: '7', role: 'user' });
    (Location.requestForegroundPermissionsAsync as jest.Mock).mockResolvedValue({ status: 'granted' });
    (Location.getCurrentPositionAsync as jest.Mock).mockResolvedValue({
      coords: { latitude: 17.385, longitude: 78.4867 },
    });
    (authFetch as jest.Mock).mockImplementation(async (url: string) => {
      if (url.startsWith('/workers/smart-match')) {
        if (url.includes('q=Plumber')) {
          return okResponse([
            {
              id: 42,
              full_name: 'Ramesh Kumar',
              skill: 'Plumber',
              rating: 4.8,
              hourly_rate: 500,
              service_price: 750,
              aadhaar_verified: true,
              verified: true,
              distance_km: 2.34,
            },
          ]);
        }
        return okResponse([
          {
            id: 10,
            full_name: 'Suresh Rao',
            skill: 'Painter',
            rating: 4.2,
            hourly_rate: 400,
            aadhaar_verified: false,
          },
        ]);
      }
      return okResponse({});
    });
  });

  it('requests location with filter_by_radius=false on default Home Page, displays distance when available, and removes hourly labels', async () => {
    (authFetch as jest.Mock).mockImplementation(async (url: string) => {
      if (url.startsWith('/workers/smart-match')) {
        return okResponse([
          {
            id: 10,
            full_name: 'Suresh Rao',
            skill: 'Painter',
            rating: 4.2,
            hourly_rate: 400,
            aadhaar_verified: false,
            distance_km: null,
          },
          {
            id: 11,
            full_name: 'Katta Sanjay',
            skill: 'General Worker',
            rating: 4.3,
            hourly_rate: 600,
            aadhaar_verified: false,
            distance_km: 32.2,
          },
        ]);
      }
      return okResponse({});
    });

    const { findByText, queryByText } = render(<HomePage />);

    expect(await findByText('Suresh Rao')).toBeTruthy();
    expect(await findByText('Katta Sanjay')).toBeTruthy();
    expect(await findByText('Available Workers')).toBeTruthy();
    expect(await findByText('₹400')).toBeTruthy();
    expect(await findByText('Distance N/A')).toBeTruthy();
    expect(await findByText(/32\.2 km/)).toBeTruthy();
    expect(queryByText(/\/hr|\/hour/i)).toBeNull();
    expect(queryByText('Verified')).toBeNull();
    expect(queryByText('Location unavailable — distance hidden')).toBeNull();

    expect(Location.requestForegroundPermissionsAsync).toHaveBeenCalled();
    const initialCall = (authFetch as jest.Mock).mock.calls
      .map(([u]) => String(u))
      .find((u) => u.startsWith('/workers/smart-match'));
    expect(initialCall).not.toContain('verified_only=true');
    expect(initialCall).toContain('lat=17.385');
    expect(initialCall).toContain('lng=78.4867');
    expect(initialCall).toContain('filter_by_radius=false');
  });

  it('searches nearby verified workers with rating, service price, and distance', async () => {
    const { findByText, getByPlaceholderText, getByText } = render(<HomePage />);

    expect(await findByText('Suresh Rao')).toBeTruthy();

    fireEvent.changeText(
      getByPlaceholderText('Say or type what you need — AI will find it'),
      '  Plumber  ',
    );

    await waitFor(() => {
      const urls = (authFetch as jest.Mock).mock.calls.map(([u]) => String(u));
      expect(
        urls.some(
          (u) =>
            u.startsWith('/workers/smart-match?') &&
            u.includes('q=Plumber') &&
            !u.includes('verified_only=true') &&
            u.includes('filter_by_radius=false') &&
            u.includes('lat=17.385') &&
            u.includes('lng=78.4867') &&
            !u.includes('sort_by='),
        ),
      ).toBe(true);
    });

    expect(await findByText('Ramesh Kumar')).toBeTruthy();
    expect(getByText('Available Workers')).toBeTruthy();
    expect(getByText('Verified')).toBeTruthy();
    expect(getByText(/4\.8/)).toBeTruthy();
    expect(getByText('₹750')).toBeTruthy();
    expect(getByText(/2\.3 km/)).toBeTruthy();

    fireEvent.press(getByText('More'));
    expect(mockPush).toHaveBeenCalledWith({ pathname: '/worker_info', params: { id: '42' } });
  });

  it('shows empty results message when a search matches no workers', async () => {
    (authFetch as jest.Mock).mockImplementation(async (url: string) => {
      if (url.includes('q=NoSuchService')) return okResponse([]);
      return okResponse([]);
    });

    const { findByText, getByPlaceholderText } = render(<HomePage />);
    fireEvent.changeText(
      getByPlaceholderText('Say or type what you need — AI will find it'),
      'NoSuchService',
    );

    expect(await findByText('No workers found')).toBeTruthy();
  });

  it('shows the location hint and withholds the Verified badge for Aadhaar alone', async () => {
    (Location.requestForegroundPermissionsAsync as jest.Mock).mockResolvedValue({ status: 'denied' });
    (authFetch as jest.Mock).mockImplementation(async (url: string) => {
      if (url.startsWith('/profiles/user/')) return okResponse({ latitude: null, longitude: null });
      if (url.startsWith('/workers/smart-match') && url.includes('q=Electrician')) {
        return okResponse([
          {
            id: 99,
            full_name: 'Anita Sharma',
            skill: 'Electrician',
            rating: 4.9,
            hourly_rate: 600,
            aadhaar_verified: true,
            verified: false,
            distance_km: null,
          },
        ]);
      }
      return okResponse([]);
    });

    const { findByText, getByPlaceholderText, queryByText } = render(<HomePage />);
    expect(await findByText('Location unavailable — distance hidden')).toBeTruthy();

    fireEvent.changeText(
      getByPlaceholderText('Say or type what you need — AI will find it'),
      'Electrician',
    );

    expect(await findByText('Anita Sharma')).toBeTruthy();
    expect(queryByText('Verified')).toBeNull();
    expect(await findByText('Location unavailable — distance hidden')).toBeTruthy();
    expect(queryByText(/km/)).toBeNull();

    const searchCall = (authFetch as jest.Mock).mock.calls
      .map(([u]) => String(u))
      .find((u) => u.includes('q=Electrician'));
    expect(searchCall).not.toContain('verified_only=true');
    expect(searchCall).not.toContain('lat=');
    expect(searchCall).not.toContain('lng=');
  });

  it('shows error state and retry button when the search API fails', async () => {
    (authFetch as jest.Mock).mockImplementation(async (url: string) => {
      if (url.includes('q=Plumber')) {
        return { ok: false, status: 500, json: async () => ({ detail: 'Server error' }) };
      }
      return okResponse([]);
    });

    const { findByText, getByPlaceholderText } = render(<HomePage />);
    fireEvent.changeText(
      getByPlaceholderText('Say or type what you need — AI will find it'),
      'Plumber',
    );

    expect(await findByText('Could not load workers. Check your connection and try again.')).toBeTruthy();
    expect(await findByText('Retry')).toBeTruthy();
  });

  it('shows empty rating state when a searched worker has zero reviews', async () => {
    (authFetch as jest.Mock).mockImplementation(async (url: string) => {
      if (url.includes('q=Plumber')) {
        return okResponse([
          {
            id: 1,
            full_name: 'Ramesh Kumar',
            skill: 'Plumbing',
            rating: 4.8,
            review_count: 0,
            hourly_rate: 250,
            aadhaar_verified: true,
            distance_km: 1.5,
          },
        ]);
      }
      return okResponse([]);
    });

    const { findByText, getByPlaceholderText, queryByText } = render(<HomePage />);
    fireEvent.changeText(
      getByPlaceholderText('Say or type what you need — AI will find it'),
      'Plumber',
    );

    expect(await findByText('No ratings')).toBeTruthy();
    expect(queryByText(/4\.8/)).toBeNull();
    expect(await findByText('₹250')).toBeTruthy();
    expect(queryByText(/\/hr|\/hour/i)).toBeNull();
    expect(await findByText(/1\.5 km/)).toBeTruthy();
  });

  it('sends Telugu service search text cleanly to smart-match', async () => {
    const teluguQuery = 'నాకు ఎలక్ట్రీషియన్ కావాలి';
    (authFetch as jest.Mock).mockImplementation(async (url: string) => {
      if (url.startsWith('/workers/smart-match') && url.includes('q=')) {
        return okResponse([
          {
            id: 55,
            full_name: 'Kiran Reddy',
            skill: 'Electrician',
            rating: 4.6,
            review_count: 3,
            hourly_rate: 500,
            aadhaar_verified: true,
            distance_km: 1.8,
          },
        ]);
      }
      return okResponse([]);
    });

    const { findByText, getByPlaceholderText, queryByText } = render(<HomePage />);
    fireEvent.changeText(
      getByPlaceholderText('Say or type what you need — AI will find it'),
      teluguQuery,
    );

    expect(await findByText('Kiran Reddy')).toBeTruthy();
    expect(await findByText('₹500')).toBeTruthy();
    expect(queryByText(/\/hr|\/hour/i)).toBeNull();
    expect(await findByText(/1\.8 km/)).toBeTruthy();
  });

  it('renders New Worker badge and neutral price fairness copy from backend results', async () => {
    (authFetch as jest.Mock).mockImplementation(async (url: string) => {
      if (url.startsWith('/workers/smart-match')) {
        return okResponse([
          {
            id: 201,
            full_name: 'Asha Devi',
            skill: 'Plumber',
            rating: 4.5,
            review_count: 8,
            hourly_rate: 500,
            distance_km: 1.2,
            is_new_worker: false,
            price_fairness: {
              worker_price: 500,
              area_average_price: 380,
              price_difference_percent: 31.58,
              price_fairness: 'above_average',
              comparable_count: 5,
              price_unit: 'hourly',
            },
          },
          {
            id: 202,
            full_name: 'Nikhil Rao',
            skill: 'Plumber',
            rating: 0,
            review_count: 0,
            hourly_rate: 350,
            distance_km: 2.0,
            is_new_worker: true,
            is_exploration_slot: true,
            price_fairness: {
              worker_price: 350,
              area_average_price: 380,
              price_difference_percent: -7.89,
              price_fairness: 'near_average',
              comparable_count: 5,
              price_unit: 'hourly',
            },
          },
          {
            id: 203,
            full_name: 'Meena Kumari',
            skill: 'Plumber',
            rating: 4.2,
            review_count: 4,
            hourly_rate: 300,
            distance_km: 3.1,
            is_new_worker: false,
            price_fairness: {
              worker_price: 300,
              area_average_price: null,
              price_difference_percent: null,
              price_fairness: 'insufficient_data',
              comparable_count: 2,
              price_unit: 'hourly',
            },
          },
        ]);
      }
      return okResponse({});
    });

    const { findByText, getAllByText, queryByText } = render(<HomePage />);
    expect(await findByText('Asha Devi')).toBeTruthy();
    expect(await findByText('Nikhil Rao')).toBeTruthy();
    expect(await findByText('Meena Kumari')).toBeTruthy();
    expect(getAllByText('New Worker')).toHaveLength(1);
    expect(await findByText('31.58% above local average')).toBeTruthy();
    expect(await findByText('Near local average')).toBeTruthy();
    expect(await findByText('Not enough local price data for comparison.')).toBeTruthy();
    expect(queryByText(/\/hr|\/hour/i)).toBeNull();
  });

  it('sends explicit sort_by when the user selects a sort chip', async () => {
    const { findByText, getByLabelText, getByText } = render(<HomePage />);
    expect(await findByText('Suresh Rao')).toBeTruthy();

    fireEvent.press(getByLabelText('Open filters'));
    fireEvent.press(await findByText('📍 Nearest'));
    fireEvent.press(getByText('Apply'));

    await waitFor(() => {
      const urls = (authFetch as jest.Mock).mock.calls.map(([u]) => String(u));
      expect(urls.some((u) => u.includes('sort_by=location'))).toBe(true);
    });
  });

  it('applies verified_only and radius filtering only when the user selects them in Filters', async () => {
    const { findByText, getByLabelText, getByPlaceholderText, getByText } = render(<HomePage />);
    expect(await findByText('Suresh Rao')).toBeTruthy();

    fireEvent.press(getByLabelText('Open filters'));
    fireEvent.press(await findByText('✓ Verified only'));
    fireEvent.changeText(getByPlaceholderText('e.g. 5'), '15');
    fireEvent.press(getByText('Apply'));

    await waitFor(() => {
      const urls = (authFetch as jest.Mock).mock.calls.map(([u]) => String(u));
      expect(
        urls.some(
          (u) =>
            u.includes('verified_only=true') &&
            u.includes('radius=15') &&
            !u.includes('filter_by_radius=false'),
        ),
      ).toBe(true);
    });
  });

  it('ignores an old extraction after typing a different trade', async () => {
    let resolve!: (value: unknown) => void;
    (aiExtract as jest.Mock).mockReturnValueOnce(new Promise(done => { resolve = done; }));
    const screen = render(<HomePage />);
    const input = screen.getByPlaceholderText(/Say or type/);
    fireEvent.changeText(input, 'repair sink');
    fireEvent(input, 'submitEditing');
    await waitFor(() => expect(aiExtract).toHaveBeenCalled(), {timeout:3000});
    fireEvent.changeText(input, 'Painter');
    resolve({domain:'Plumber'});
    await waitFor(() => expect(authFetch).toHaveBeenCalledWith(expect.stringContaining('q=Painter'), expect.anything()));
    expect(input.props.value).toBe('Painter');
  });

  it('confirms voice constraints, reuses the domain and clears the schedule', async () => {
    const words = 'fix my tap tomorrow 3pm ₹500 3 km';
    (webSTTControlled as jest.Mock).mockImplementation(() => ({result:Promise.resolve(words), stop:jest.fn()}));
    (aiExtract as jest.Mock).mockResolvedValue({domain:'Plumber'});
    const screen = render(<HomePage />);
    fireEvent.press(screen.getByLabelText('Search by voice'));
    const apply = await screen.findByText(/Apply.*₹500/);
    await screen.findByDisplayValue('Plumber', {}, {timeout:3000});
    expect(JSON.stringify((authFetch as jest.Mock).mock.calls)).not.toContain('max_wage=');
    fireEvent.press(apply);
    await waitFor(() => {
      const url = (authFetch as jest.Mock).mock.calls.map(([u]) => u).find(u => u.includes('max_wage=500'));
      expect(url).toContain('radius=3');
      expect(url).toContain('requested_date=');
      expect(url).toContain('requested_time=15%3A00');
    }, {timeout:3000});
    fireEvent.press(screen.getByText(/15:00.*Clear/));
    expect(screen.queryByText(/15:00.*Clear/)).toBeNull();
    fireEvent.press(screen.getByLabelText('Search by voice'));
    await screen.findByDisplayValue('Plumber', {}, {timeout:3000});
    expect(aiExtract).toHaveBeenCalledTimes(1);
  });

  it('preserves the text when a provider fails', async () => {
    (aiExtract as jest.Mock).mockRejectedValueOnce(new Error('offline'));
    const screen = render(<HomePage />);
    const input = screen.getByPlaceholderText(/Say or type/);
    fireEvent.changeText(input,'broken tap');
    fireEvent(input,'submitEditing');
    await screen.findByText('Searching with your own words', {}, {timeout:3000});
    expect(input.props.value).toBe('broken tap');
  });
});
