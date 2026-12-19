import React from 'react';
import { render, fireEvent, waitFor } from '@testing-library/react-native';

import LoginScreen from '../app/login';
import { AdminBottomNav, AdminScreenHeader } from '../components/admin-portal-header';
import AdminSearchUsersScreen from '../app/admin_search_users';
import AdminReportedUsersScreen from '../app/admin_reported_users';
import AdminModerationScreen from '../app/admin_moderation';
import AdminAuditLogsScreen from '../app/admin_audit_logs';
import ComplaintsScreen from '../app/complaints';

const mockPush = jest.fn();
const mockReplace = jest.fn();
const mockBack = jest.fn();
let mockParams: Record<string, string> = {};

jest.mock('expo-router', () => ({
  usePathname: () => '/admin_search_users',
  useFocusEffect: (cb: any) => {
    const ReactLib = jest.requireActual<typeof import('react')>('react');
    ReactLib.useEffect(() => {
      const cleanup = cb();
      return typeof cleanup === 'function' ? cleanup : undefined;
    }, []);
  },
  useRouter: () => ({ push: mockPush, replace: mockReplace, back: mockBack }),
  Stack: { Screen: () => null },
  useLocalSearchParams: () => mockParams,
}));

jest.mock('@/lib/storage', () => ({
  storage: { get: jest.fn(), set: jest.fn(), remove: jest.fn() },
}));

jest.mock('@/lib/push', () => ({
  unregisterPush: jest.fn().mockResolvedValue(undefined),
  registerForPushNotificationsAsync: jest.fn().mockResolvedValue(undefined),
  ensurePushSetup: jest.fn().mockResolvedValue(undefined),
}));

jest.mock('@/lib/socket', () => ({
  disconnectSocket: jest.fn(),
  connectSocket: jest.fn(),
  ensureSocket: jest.fn(),
}));

jest.mock('@/lib/image-picker', () => ({
  pickImageWithPreview: jest.fn().mockResolvedValue(null),
}));

jest.mock('@/lib/upload', () => ({
  uploadMultipart: jest.fn().mockResolvedValue({ url: 'https://example.com/ev.jpg' }),
}));

const mockGetAuth = jest.fn();
const mockAuthFetch = jest.fn();
const mockExpectJson = jest.fn();
const mockClearAll = jest.fn().mockResolvedValue(undefined);
const mockSaveAuth = jest.fn().mockResolvedValue(undefined);

jest.mock('@/lib/api', () => ({
  getAuth: (...args: any[]) => mockGetAuth(...args),
  authFetch: (...args: any[]) => mockAuthFetch(...args),
  expectJson: (...args: any[]) => mockExpectJson(...args),
  clearAllWorkMitraStorage: (...args: any[]) => mockClearAll(...args),
  saveAuth: (...args: any[]) => mockSaveAuth(...args),
  API_URL: 'http://localhost:8000',
  BASE_URL: 'http://localhost:8000',
}));

const mockLoginRequest = jest.fn();
jest.mock('@/lib/auth-api', () => ({
  loginRequest: (...args: any[]) => mockLoginRequest(...args),
}));

describe('R4 Admin Portal & Complaints Frontend Integration', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockParams = {};
    mockGetAuth.mockResolvedValue({
      token: 'admin-jwt-token',
      role: 'admin',
      userId: 1,
      name: 'WorkMithra Admin',
      email: 'admin@workmithra.test',
    });
    mockAuthFetch.mockImplementation(async (path: string) => ({ ok: true, path }));
    mockExpectJson.mockImplementation(async (res: any) => {
      const p: string = res?.path || '';
      if (p.startsWith('/admin/users/worker/')) {
        return {
          profile: {
            id: 7,
            display_id: 'WKR007',
            role: 'worker',
            role_label: 'Worker',
            full_name: 'Arjun Reddy',
            phone_masked: 'XXXXXX4321',
            email_masked: 'ar***@example.com',
            city: 'Bengaluru',
            skill: 'Electrician',
            experience_years: 4,
            hourly_rate: 400,
            aadhaar_verified: true,
            account_status: 'active',
            moderation_status: 'active',
            is_active: true,
            total_bookings: 12,
            completed_bookings: 10,
            average_rating: 4.8,
            complaint_count: 1,
          },
          bookings: [],
          reviews: [],
          complaints: [],
          moderation_history: [],
        };
      }
      if (p.startsWith('/admin/users/search')) {
        return {
          items: [
            {
              id: 7,
              display_id: 'WKR007',
              role: 'worker',
              role_label: 'Worker',
              full_name: 'Arjun Reddy',
              phone_masked: 'XXXXXX4321',
              city: 'Bengaluru',
              account_status: 'active',
              is_active: true,
              total_bookings: 12,
              completed_bookings: 10,
              average_rating: 4.8,
              complaint_count: 1,
              created_at: '2026-12-01T10:00:00',
            },
          ],
          total: 1,
          skip: 0,
          limit: 30,
        };
      }
      if (p.startsWith('/admin/complaints')) {
        return {
          items: [
            {
              id: 1,
              complaint_code: 'CMP-001',
              reporter_id: 3,
              reporter_role: 'user',
              reporter_name: 'Riya Sharma',
              reported_id: 7,
              reported_role: 'worker',
              reported_name: 'Arjun Reddy',
              booking_id: 55,
              category: 'Poor service quality',
              priority: 'high',
              description: 'Arrived 2 hours late.',
              status: 'submitted',
              created_at: '2026-12-19T10:20:00',
            },
          ],
          total: 1,
          skip: 0,
          limit: 30,
        };
      }
      if (p.startsWith('/admin/reported-users')) {
        return {
          items: [
            {
              id: 7,
              display_id: 'WKR007',
              role: 'worker',
              role_label: 'Worker',
              full_name: 'Rakesh Kumar',
              report_count: 3,
              latest_report_at: '2026-12-19T09:00:00',
              account_status: 'active',
              risk_indicator: 'Flagged',
            },
          ],
          total: 1,
          skip: 0,
          limit: 30,
        };
      }
      if (p.startsWith('/admin/audit-logs')) {
        return {
          items: [
            {
              id: 101,
              actor_id: 1,
              actor_role: 'admin',
              actor_label: 'Admin: samhitha176',
              action: 'moderation.suspend',
              description: 'Admin suspended worker account (ID: WKR007) — 7 days',
              resource_type: 'worker',
              resource_id: 'WKR007',
              result: 'success',
              created_at: '2026-12-19T11:24:00',
            },
          ],
          total: 1,
          skip: 0,
          limit: 30,
        };
      }
      if (p === '/complaints/mine') {
        return [
          {
            id: 11,
            complaint_code: 'CMP-011',
            reported_id: 7,
            reported_role: 'worker',
            reported_name: 'Arjun Reddy',
            booking_id: 55,
            category: 'Poor service quality',
            priority: 'high',
            description: 'Incomplete repair.',
            evidence_urls: [],
            status: 'resolved',
            resolution_message: 'Warning issued.',
            created_at: '2026-12-19T08:00:00',
          },
        ];
      }
      if (p === '/bookings/') {
        return [
          {
            id: 55,
            worker_id: 7,
            status: 'completed',
            problem_description: 'Pipe leak',
            worker: { id: 7, full_name: 'Arjun Reddy' },
          },
        ];
      }
      if (p === '/complaints/') {
        return {
          id: 12,
          complaint_code: 'CMP-012',
          status: 'submitted',
        };
      }
      return {};
    });
  });

  it('toggles Admin Login mode on login screen and submits role=admin', async () => {
    mockLoginRequest.mockResolvedValue({
      access_token: 'admin-jwt',
      user: { id: 1, role: 'admin', full_name: 'Admin User', email: 'admin@workmithra.test' },
    });

    const { getByText, getByPlaceholderText } = render(<LoginScreen />);
    const adminBtn = getByText('Admin Login');
    fireEvent.press(adminBtn);

    expect(getByText('Admin Portal')).toBeTruthy();
    fireEvent.changeText(getByPlaceholderText('example@mail.com'), 'admin@workmithra.test');
    fireEvent.changeText(getByPlaceholderText('Enter your password'), 'AdminSecret123!');
    fireEvent.press(getByText('Login'));

    await waitFor(() => {
      expect(mockLoginRequest).toHaveBeenCalledWith(
        'admin@workmithra.test',
        'AdminSecret123!',
        'admin'
      );
      expect(mockReplace).toHaveBeenCalledWith('/admin_search_users');
    });
  }, 15000);

  it('renders fixed AdminBottomNav with 4 tabs (no floating drawer or Complaint Management)', async () => {
    const { getByTestId, getByText, queryByText } = render(
      <>
        <AdminScreenHeader title="Search Users" />
        <AdminBottomNav currentTab="users" />
      </>
    );

    expect(getByTestId('admin-bottom-nav')).toBeTruthy();
    expect(getByTestId('admin-logout-btn')).toBeTruthy();
    expect(getByText('Users')).toBeTruthy();
    expect(getByText('Reported')).toBeTruthy();
    expect(getByText('Moderate')).toBeTruthy();
    expect(getByText('Logs')).toBeTruthy();
    expect(queryByText('Complaint Management')).toBeNull();
    expect(queryByText('Admin Portal')).toBeNull();

    expect(getByTestId('admin-tab-users').props.accessibilityState.selected).toBe(true);
    expect(getByTestId('admin-tab-reported').props.accessibilityState.selected).toBe(false);

    fireEvent.press(getByTestId('admin-tab-reported'));
    expect(mockReplace).toHaveBeenCalledWith('/admin_reported_users');

    fireEvent.press(getByTestId('admin-tab-moderation'));
    expect(mockReplace).toHaveBeenCalledWith('/admin_moderation');

    fireEvent.press(getByTestId('admin-tab-audit_logs'));
    expect(mockReplace).toHaveBeenCalledWith('/admin_audit_logs');
  });

  it('renders Search Users screen with backend data and constrains detail modal to mobile width', async () => {
    const { findByText, getByText, getByTestId } = render(<AdminSearchUsersScreen />);
    const workerCard = await findByText('Arjun Reddy');
    expect(workerCard).toBeTruthy();
    expect(getByText(/WKR007/)).toBeTruthy();
    expect(getByText('Search Users')).toBeTruthy();
    expect(getByTestId('admin-bottom-nav')).toBeTruthy();

    fireEvent.press(workerCard);
    const sheet = await waitFor(() => getByTestId('user-detail-modal-sheet'));
    const flatStyle = Array.isArray(sheet.props.style)
      ? Object.assign({}, ...sheet.props.style)
      : sheet.props.style;
    expect(flatStyle.maxWidth).toBe(390);
    expect(flatStyle.width).toBe('100%');
    expect(await findByText('Revoke Verify')).toBeTruthy();
    expect(getByText('Moderate Account')).toBeTruthy();
  });

  it('renders Reported Users screen without auto-suspending flagged users', async () => {
    const { findByText, getByText } = render(<AdminReportedUsersScreen />);
    expect(await findByText('Rakesh Kumar')).toBeTruthy();
    expect(getByText(/3 reports/)).toBeTruthy();
    expect(getByText(/Status:\s*active/i)).toBeTruthy();
  });

  it('renders User Moderation screen with all 5 moderation actions', async () => {
    mockParams = { targetId: '7', targetRole: 'worker', targetName: 'Arjun Reddy' };
    const { findByText, getByText } = render(<AdminModerationScreen />);
    expect(await findByText('User Moderation')).toBeTruthy();
    expect(getByText('Issue Warning')).toBeTruthy();
    expect(getByText('Temporary Suspension')).toBeTruthy();
    expect(getByText('Deactivate Account')).toBeTruthy();
    expect(getByText('Permanently Block')).toBeTruthy();
    expect(getByText('Reinstate Account')).toBeTruthy();
  });

  it('renders Audit Logs screen with real backend cards', async () => {
    const { findByText, getByText } = render(<AdminAuditLogsScreen />);
    expect(await findByText(/Admin suspended worker account/)).toBeTruthy();
    expect(getByText(/samhitha176/)).toBeTruthy();
    expect(getByText('Audit Logs')).toBeTruthy();
  });

  it('renders customer/worker Complaints screen and displays tracked complaint', async () => {
    mockGetAuth.mockResolvedValue({
      token: 'user-jwt',
      role: 'user',
      userId: 3,
      name: 'Riya',
    });
    mockParams = { tab: 'mine' };
    const { findByText, getByText } = render(<ComplaintsScreen />);
    expect(await findByText('CMP-011')).toBeTruthy();
    expect(getByText('Warning issued.')).toBeTruthy();
  });
});
