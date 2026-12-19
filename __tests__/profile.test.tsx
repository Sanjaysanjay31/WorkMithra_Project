import React from 'react';
import { fireEvent, render, waitFor } from '@testing-library/react-native';
import * as Location from 'expo-location';
import ProfileScreen from '../app/profile';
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

describe('ProfileScreen component', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    (getAuth as jest.Mock).mockResolvedValue({ id: '6', role: 'user' });
    (Location.requestForegroundPermissionsAsync as jest.Mock).mockResolvedValue({ status: 'granted' });
    (Location.getCurrentPositionAsync as jest.Mock).mockResolvedValue({
      coords: { latitude: 17.385, longitude: 78.4867 },
    });
    (authFetch as jest.Mock).mockImplementation(async (url: string, opts?: any) => {
      if (opts?.method === 'PUT') return { ok: true, status: 200, json: async () => ({}) };
      if (url.startsWith('/reviews/')) return { ok: true, status: 200, json: async () => [] };
      return {
        ok: true,
        status: 200,
        json: async () => ({
          id: 6,
          full_name: 'Sita Devi',
          phone: '+918888888888',
          latitude: null,
          longitude: null,
        }),
      };
    });
  });

  it('should render correctly', () => {
    const { toJSON } = render(<ProfileScreen />);
    expect(toJSON()).toBeDefined();
  });

  it('captures current GPS location and saves latitude/longitude on Save Changes', async () => {
    const { findByLabelText, findByText } = render(<ProfileScreen />);
    expect(await findByText('Sita Devi')).toBeTruthy();

    fireEvent.press(await findByLabelText('Use current location'));
    expect(await findByText('Location captured — tap Save Changes to update')).toBeTruthy();

    fireEvent.press(await findByText(/^\s*Save Changes\s*$/));
    await waitFor(() => {
      expect((authFetch as jest.Mock).mock.calls.some(([url, opts]) =>
        url === '/profiles/user/6' &&
        opts?.method === 'PUT' &&
        opts?.json?.latitude === 17.385 &&
        opts?.json?.longitude === 78.4867,
      )).toBe(true);
    });
  });
});
