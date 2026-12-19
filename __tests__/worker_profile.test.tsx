import React from 'react';
import { fireEvent, render, waitFor } from '@testing-library/react-native';
import * as Location from 'expo-location';
import WorkerProfile from '../app/worker_profile';
import { authFetch, getAuth } from '@/lib/api';

jest.mock('expo-router', () => ({
  usePathname: () => '/',
  useFocusEffect: (cb: any) => { jest.requireActual<typeof import('react')>('react').useEffect(cb, []); },
  useRouter: () => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn() }),
  Stack: { Screen: () => null },
  useLocalSearchParams: () => ({ id: '1' }),
}));
jest.mock('expo-location', () => ({
  Accuracy: { Balanced: 3 },
  requestForegroundPermissionsAsync: jest.fn(),
  getCurrentPositionAsync: jest.fn(),
}));
jest.mock('@/lib/storage', () => ({
  storage: { get: jest.fn().mockResolvedValue(null), set: jest.fn(), remove: jest.fn() },
}));
jest.mock('@/lib/api', () => ({
  authFetch: jest.fn(),
  getAuth: jest.fn(),
  readApiError: jest.fn(),
}));
jest.mock('@/lib/availability', () => ({
  listAvailability: jest.fn().mockResolvedValue([]),
  upsertAvailability: jest.fn(),
}));

describe('WorkerProfile component', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    (getAuth as jest.Mock).mockResolvedValue({ id: '7', role: 'worker' });
    (Location.requestForegroundPermissionsAsync as jest.Mock).mockResolvedValue({ status: 'granted' });
    (Location.getCurrentPositionAsync as jest.Mock).mockResolvedValue({
      coords: { latitude: 17.44, longitude: 78.38 },
    });
    (authFetch as jest.Mock).mockImplementation(async (url: string, opts?: any) => {
      if (opts?.method === 'PUT') return { ok: true, status: 200, json: async () => ({}) };
      if (url.startsWith('/reviews/')) return { ok: true, status: 200, json: async () => [] };
      return {
        ok: true,
        status: 200,
        json: async () => ({
          id: 7,
          full_name: 'Ravi Kumar',
          phone: '+919999999999',
          skill: 'Plumber',
          latitude: null,
          longitude: null,
        }),
      };
    });
  });

  it('should render correctly', () => {
    const { toJSON } = render(<WorkerProfile />);
    expect(toJSON()).toBeDefined();
  });

  it('captures current GPS location and saves latitude/longitude on Save Changes', async () => {
    const { findByLabelText, findByText } = render(<WorkerProfile />);
    expect(await findByText('Ravi Kumar')).toBeTruthy();

    fireEvent.press(await findByLabelText('Use current location'));
    expect(await findByText('Location captured — tap Save Changes to update')).toBeTruthy();

    fireEvent.press(await findByText(/^\s*Save Changes\s*$/));
    await waitFor(() => {
      expect((authFetch as jest.Mock).mock.calls.some(([url, opts]) =>
        url === '/workers/7' &&
        opts?.method === 'PUT' &&
        opts?.json?.latitude === 17.44 &&
        opts?.json?.longitude === 78.38,
      )).toBe(true);
    });
  });
});
