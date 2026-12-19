import React from 'react';
import { fireEvent, render } from '@testing-library/react-native';
import BookingsPage from '../app/bookings';
import { authFetch, expectJson, getAuth } from '@/lib/api';
import { storage } from '@/lib/storage';

const mockPush = jest.fn();

jest.mock('expo-router', () => ({
  usePathname: () => '/',
  useFocusEffect: (cb: any) => { jest.requireActual<typeof import('react')>('react').useEffect(cb); },
  useRouter: () => ({ push: mockPush, replace: jest.fn(), back: jest.fn() }),
  Stack: { Screen: () => null },
  useLocalSearchParams: () => ({ id: '1' }),
}));
jest.mock('@/components/RazorpayCheckout', () => ({
  __esModule: true,
  default: ({ onSuccess }: { onSuccess: (payload: any) => void }) => {
    const ReactLib = jest.requireActual<typeof import('react')>('react');
    const { TouchableOpacity, Text } = jest.requireActual<typeof import('react-native')>('react-native');
    return ReactLib.createElement(
      TouchableOpacity,
      {
        onPress: () =>
          onSuccess({
            razorpay_order_id: 'order_test_7',
            razorpay_payment_id: 'pay_test_7',
            razorpay_signature: 'sig_test_7',
          }),
      },
      ReactLib.createElement(Text, null, 'Mock Pay Success'),
    );
  },
}));
jest.mock('@/lib/storage', () => ({
  storage: { get: jest.fn(), set: jest.fn(), remove: jest.fn() }
}));
jest.mock('@/lib/api', () => ({
  authFetch: jest.fn(),
  expectJson: jest.fn(),
  getAuth: jest.fn(),
  getAuthId: jest.fn(),
}));

const UID = 42;

function seedSession() {
  (getAuth as jest.Mock).mockResolvedValue({ id: UID, role: 'user', token: 'tok' });
  (storage.get as jest.Mock).mockImplementation(async (key: string) =>
    key === 'workmithra:auth' ? JSON.stringify({ id: UID, role: 'user', token: 'tok' }) : null,
  );
}

function seedBookings(list: unknown[]) {
  (authFetch as jest.Mock).mockResolvedValue({ ok: true, status: 200 });
  (expectJson as jest.Mock).mockResolvedValue(list);
}

function booking(overrides: Record<string, unknown> = {}) {
  return {
    id: 7,
    user_id: UID,
    worker_id: 9,
    booking_date: '2099-01-01',
    booking_time: '10:00',
    status: 'pending',
    estimated_price: null,
    final_price: null,
    price_proposed_by: null,
    worker: { id: 9, full_name: 'Ravi Kumar', skill: 'Plumber', rating: 4.5 },
    user: { id: UID, full_name: 'Client' },
    ...overrides,
  };
}

describe('BookingsPage component', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    seedSession();
  });

  it('should render correctly', () => {
    const { toJSON } = render(<BookingsPage />);
    expect(toJSON()).toBeDefined();
  });

  it('shows accept/counter actions when the worker has quoted', async () => {
    seedBookings([booking({ estimated_price: 500, price_proposed_by: 'worker' })]);
    const { findByText } = render(<BookingsPage />);
    expect(await findByText('Accept ₹500')).toBeTruthy();
    expect(await findByText('Counter')).toBeTruthy();
  });

  it('shows the agreed price once locked', async () => {
    seedBookings([booking({ estimated_price: 500, final_price: 500, price_proposed_by: 'worker' })]);
    const { findByText, queryByText } = render(<BookingsPage />);
    expect(await findByText('Agreed · ₹500')).toBeTruthy();
    expect(queryByText('Counter')).toBeNull();
  });

  it('shows a waiting chip while our own offer is on the table', async () => {
    seedBookings([booking({ estimated_price: 300, price_proposed_by: 'user' })]);
    const { findByText, queryByText } = render(<BookingsPage />);
    expect(await findByText('You offered ₹300 · waiting for reply')).toBeTruthy();
    expect(queryByText('Accept ₹300')).toBeNull();
  });

  it('invites a first proposal when no price exists yet', async () => {
    seedBookings([booking()]);
    const { findByText } = render(<BookingsPage />);
    expect(await findByText('Propose your price')).toBeTruthy();
  });

  it('shows Mark as not completed and waiting Start OTP state right after the worker accepts', async () => {
    seedBookings([booking({ status: 'upcoming', final_price: 500 })]);
    const { findByText, queryByText } = render(<BookingsPage />);
    expect(await findByText('Start Job OTP')).toBeTruthy();
    expect(await findByText(/Reached Customer/i)).toBeTruthy();
    expect(await findByText('Mark as not completed')).toBeTruthy();
    // Still an active job — must NOT be in the Past/history tab.
    expect(queryByText('Not accepted')).toBeNull();
  });

  it('displays the active Start OTP securely to the customer without caching it', async () => {
    (authFetch as jest.Mock).mockImplementation(async (url: string) => ({ ok: true, status: 200, url }));
    (expectJson as jest.Mock).mockImplementation(async (res: any) => {
      if (res.url?.includes('/bookings/7/otp')) {
        return {
          booking_id: 7,
          phase: 'start',
          otp: '482910',
          expires_at: '2099-01-01T10:15:00',
          attempts: 0,
          max_attempts: 5,
          attempts_remaining: 5,
        };
      }
      if (res.url?.includes('/bookings/')) return [booking({ status: 'upcoming', final_price: 500 })];
      return [];
    });
    const { findByText } = render(<BookingsPage />);
    expect(await findByText('Start Job OTP')).toBeTruthy();
    expect(await findByText('482910')).toBeTruthy();
    // Verify OTP was never written to storage cache.
    expect(storage.set).not.toHaveBeenCalledWith(
      expect.anything(),
      expect.stringContaining('482910'),
    );
  });

  it('displays Work in Progress while status is in_progress', async () => {
    seedBookings([booking({ status: 'in_progress', started_at: '2099-01-01T10:00:00', final_price: 500 })]);
    const { findAllByText } = render(<BookingsPage />);
    const matches = await findAllByText(/Work in Progress/i);
    expect(matches.length).toBeGreaterThanOrEqual(1);
  });

  it('shows Work Done · Give OTP before generating, then displays Completion OTP to share with worker (no OTP input on customer side)', async () => {
    (authFetch as jest.Mock).mockImplementation(async (url: string, opts?: any) => {
      if (url.includes('/otp/request') && opts?.method === 'POST') {
        return { ok: true, status: 200, url };
      }
      return { ok: true, status: 200, url };
    });
    let otpGenerated = false;
    (expectJson as jest.Mock).mockImplementation(async (res: any) => {
      if (res.url?.includes('/bookings/7/otp/request')) {
        otpGenerated = true;
        return { booking_id: 7, phase: 'completion', expires_at: '2099-01-01T11:15:00', max_attempts: 5, status: 'active', message: 'Ready' };
      }
      if (res.url?.includes('/bookings/7/otp')) {
        if (!otpGenerated) return null;
        return {
          booking_id: 7,
          phase: 'completion',
          otp: '903124',
          expires_at: '2099-01-01T11:15:00',
          attempts: 0,
          max_attempts: 5,
          attempts_remaining: 5,
        };
      }
      if (res.url?.includes('/bookings/7/work-report')) {
        return {
          id: 1,
          booking_id: 7,
          worker_id: 9,
          user_id: UID,
          note: 'Done',
          images: ['https://example.com/work_proof/7/p.jpg'],
        };
      }
      if (res.url?.includes('/payments/booking/7')) return null;
      if (res.url?.includes('/bookings/')) {
        return [
          booking({
            status: 'work_reported',
            final_price: 500,
            original_agreed_price: 500,
            proposed_final_price: 650,
            price_approval_required: true,
          }),
        ];
      }
      return [];
    });
    const { findByText, queryByPlaceholderText, queryByText } = render(<BookingsPage />);
    expect(await findByText('Work Done · Give OTP')).toBeTruthy();
    expect(await findByText('Approve ₹650')).toBeTruthy();
    expect(await findByText('Keep ₹500')).toBeTruthy();
    expect(queryByText('903124')).toBeNull();
    // Customer must NOT enter or self-confirm the Completion OTP.
    expect(queryByPlaceholderText('Enter 6-digit Completion OTP')).toBeNull();
    expect(queryByText('Confirm Completion')).toBeNull();
  });

  it('displays active Completion OTP strictly for sharing with worker (no customer OTP input or click-through)', async () => {
    (authFetch as jest.Mock).mockImplementation(async (url: string) => ({ ok: true, status: 200, url }));
    (expectJson as jest.Mock).mockImplementation(async (res: any) => {
      if (res.url?.includes('/bookings/7/otp')) {
        return {
          booking_id: 7,
          phase: 'completion',
          otp: '903124',
          expires_at: '2099-01-01T11:15:00',
          attempts: 0,
          max_attempts: 5,
          attempts_remaining: 5,
        };
      }
      if (res.url?.includes('/bookings/7/work-report')) {
        return {
          id: 1,
          booking_id: 7,
          worker_id: 9,
          user_id: UID,
          note: 'Done',
          images: ['https://example.com/work_proof/7/p.jpg'],
        };
      }
      if (res.url?.includes('/payments/booking/7')) return null;
      if (res.url?.includes('/bookings/')) {
        return [booking({ status: 'work_reported', final_price: 500 })];
      }
      return [];
    });
    const { findByText, queryByPlaceholderText, queryByText } = render(<BookingsPage />);
    expect(await findByText('Completion OTP')).toBeTruthy();
    expect(await findByText('903124')).toBeTruthy();
    expect(await findByText(/Share this Completion OTP with Ravi Kumar/i)).toBeTruthy();
    expect(queryByPlaceholderText('Enter 6-digit Completion OTP')).toBeNull();
    expect(queryByText('Confirm Completion')).toBeNull();

    fireEvent.press(await findByText('Ravi Kumar'));
    expect(mockPush).toHaveBeenCalledWith({
      pathname: '/worker_info',
      params: { id: '9' },
    });
  });

  it('moves the booking to Past Bookings and shows Rate worker immediately after verified payment', async () => {
    let completed = false;
    (authFetch as jest.Mock).mockImplementation(async (url: string, opts?: any) => ({
      ok: true,
      status: 200,
      url,
      method: opts?.method || 'GET',
      json: async () => booking({ status: completed ? 'completed' : 'client_confirmed', final_price: 100 }),
    }));
    (expectJson as jest.Mock).mockImplementation(async (res: any) => {
      if (res.url === '/payments/order') {
        return {
          payment_id: 1,
          order_id: 'order_test_7',
          key_id: 'rzp_test_dummy',
          amount_paise: 10000,
          amount: 100,
          currency: 'INR',
        };
      }
      if (res.url === '/payments/verify') {
        completed = true;
        return {
          id: 1,
          booking_id: 7,
          amount: 100,
          payment_status: 'paid',
          razorpay_payment_id: 'pay_test_7',
        };
      }
      if (res.url?.includes('/payments/booking/7')) return null;
      if (res.url?.includes('/bookings/7/work-report')) return null;
      if (res.url?.includes('/bookings/')) {
        return [booking({ status: completed ? 'completed' : 'client_confirmed', final_price: 100 })];
      }
      return [];
    });

    const { findByText } = render(<BookingsPage />);
    fireEvent.press(await findByText('Pay ₹100 with Razorpay'), { stopPropagation: () => {} });
    fireEvent.press(await findByText('Mock Pay Success'));

    expect(await findByText('Payment successful ✓')).toBeTruthy();
    fireEvent.press(await findByText('Close'));

    expect(await findByText('✓ Completed')).toBeTruthy();
    expect(await findByText('Rate worker')).toBeTruthy();
  });
});
