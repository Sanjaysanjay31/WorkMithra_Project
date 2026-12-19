import React from 'react';
import { fireEvent, render, waitFor } from '@testing-library/react-native';
import UserProfile from '../app/user_profile';
import { authFetch, getAuth } from '@/lib/api';

const mockParams: Record<string, string> = { clientId: '6', clientName: 'Test Client' };

jest.mock('expo-router', () => ({
  usePathname: () => '/',
  useFocusEffect: (cb: any) => { jest.requireActual<typeof import('react')>('react').useEffect(cb, []); },
  useRouter: () => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn() }),
  Stack: { Screen: () => null },
  useLocalSearchParams: () => mockParams,
}));
jest.mock('@/lib/storage', () => ({
  storage: { get: jest.fn(), set: jest.fn(), remove: jest.fn() },
}));
jest.mock('@/lib/api', () => ({
  authFetch: jest.fn(),
  getAuth: jest.fn(),
  readApiError: jest.fn(),
}));

function okResponse(json: unknown) {
  return { ok: true, status: 200, json: async () => json };
}

describe('UserProfile component', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockParams.clientId = '6';
    mockParams.clientName = 'Test Client';
    delete mockParams.tab;
    delete mockParams.bookingId;
    (getAuth as jest.Mock).mockResolvedValue({ id: '7', role: 'worker' });
    (authFetch as jest.Mock).mockImplementation(async (url: string) => {
      if (url.startsWith('/profiles/user/')) {
        return okResponse({ id: 6, full_name: 'Test Client', city: 'Hyderabad' });
      }
      if (url.startsWith('/bookings/')) {
        return okResponse([
          { id: 12, user_id: 6, worker_id: 7, status: 'completed', problem_description: 'Tap fix', booking_date: '2026-12-01' },
        ]);
      }
      if (url === '/reviews/user/6/summary') {
        return okResponse({ count: 2, average: 3.5, distribution: { '1': 0, '2': 0, '3': 1, '4': 1, '5': 0 } });
      }
      if (url.startsWith('/reviews/?user_id=')) {
        return okResponse([]);
      }
      return okResponse({});
    });
  });

  it('should render correctly', () => {
    const { toJSON } = render(<UserProfile />);
    expect(toJSON()).toBeDefined();
  });

  it('displays server-computed customer rating summary and allows star-only worker review', async () => {
    mockParams.tab = 'reviews';
    mockParams.bookingId = '12';
    const { findByText } = render(<UserProfile />);

    expect(await findByText('3.5')).toBeTruthy();
    fireEvent.press(await findByText('Submit Review'));

    await waitFor(() => {
      expect((authFetch as jest.Mock).mock.calls.some(([url, opts]) =>
        url === '/reviews/' &&
        opts?.method === 'POST' &&
        opts?.json?.user_id === 6 &&
        opts?.json?.booking_id === 12 &&
        opts?.json?.rating === 5 &&
        opts?.json?.review_text === undefined,
      )).toBe(true);
    });
  });
});
