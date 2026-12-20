import { ui } from '@/lib/ui';
import { unregisterPush } from '@/lib/push';
import { disconnectSocket } from '@/lib/socket';
import type { ShadowStyle } from '@/lib/shadow';
import { clearAllWorkMitraStorage } from '@/lib/storage';
import { Ionicons } from '@expo/vector-icons';
import { Href, usePathname, useRouter } from 'expo-router';
import React from 'react';
import {
  Alert,
  Platform,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

export type AdminTabId = 'users' | 'reported' | 'moderation' | 'audit_logs';

type AdminNavItem = {
  id: AdminTabId;
  label: string;
  icon: 'search' | 'alert-circle' | 'shield' | 'document-text';
  route: Href;
  path: string;
};

export const ADMIN_NAV_ITEMS: AdminNavItem[] = [
  { id: 'users', label: ui("Users"), icon: 'search', route: '/admin_search_users', path: '/admin_search_users' },
  { id: 'reported', label: ui("Reported"), icon: 'alert-circle', route: '/admin_reported_users', path: '/admin_reported_users' },
  { id: 'moderation', label: ui("Moderate"), icon: 'shield', route: '/admin_moderation', path: '/admin_moderation' },
  { id: 'audit_logs', label: ui("Logs"), icon: 'document-text', route: '/admin_audit_logs', path: '/admin_audit_logs' },
];

/**
 * Shared top header for Admin Portal screens:
 * Back button + Title + optional right action + compact Logout button.
 */
export function AdminScreenHeader({
  title,
  subtitle,
  rightAction,
  onBack,
}: {
  title: string;
  subtitle?: string;
  rightAction?: React.ReactNode;
  onBack?: () => void;
}) {
  const router = useRouter();

  const handleLogout = async () => {
    const doLogout = async () => {
      disconnectSocket();
      await unregisterPush();
      await clearAllWorkMitraStorage();
      router.replace('/login');
    };
    if (Platform.OS === 'web') {
      if (typeof window === 'undefined' || window.confirm('Sign out of Admin Portal?')) {
        await doLogout();
      }
      return;
    }
    Alert.alert(ui("Logout"), ui("Sign out of Admin Portal?"), [
      { text: ui("Cancel"), style: 'cancel' },
      { text: ui("Logout"), style: 'destructive', onPress: () => { void doLogout(); } },
    ]);
  };

  return (
    <View style={styles.headerWrap}>
      <View style={styles.headerTop}>
        <TouchableOpacity
          accessibilityLabel={ui("Go back")}
          style={styles.backBtn}
          onPress={onBack ?? (() => (router.canGoBack() ? router.back() : router.replace('/admin_search_users')))}
        >
          <Ionicons name="arrow-back" size={20} color="#6F42C1" />
        </TouchableOpacity>
        <Text style={styles.headerTitle} numberOfLines={1}>{title}</Text>
        <View style={styles.headerRight}>
          {rightAction}
          <TouchableOpacity
            accessibilityLabel={ui("Logout of Admin Portal")}
            testID="admin-logout-btn"
            style={styles.logoutPill}
            activeOpacity={0.8}
            onPress={() => { void handleLogout(); }}
          >
            <Ionicons name="log-out-outline" size={15} color="#6F42C1" />
            <Text style={styles.logoutText}>{ui("Logout")}</Text>
          </TouchableOpacity>
        </View>
      </View>
      {subtitle ? <Text style={styles.headerSub}>{subtitle}</Text> : null}
    </View>
  );
}

/**
 * Fixed bottom navigation bar for Admin Portal screens.
 * Stays within mobile frame width, uses WorkMithra purple-and-white theme,
 * and highlights the active admin tab without overlapping page content.
 */
export function AdminBottomNav({ currentTab }: { currentTab?: AdminTabId }) {
  const router = useRouter();
  const pathname = usePathname();
  const bottomInset = useSafeAreaInsets().bottom;
  const bottomPad = Math.max(bottomInset, 10);

  return (
    <View
      testID="admin-bottom-nav"
      style={[styles.navWrap, { marginBottom: -bottomInset, paddingBottom: bottomPad }]}
    >
      <View style={styles.navBar}>
        {ADMIN_NAV_ITEMS.map((item) => {
          const active = pathname === item.path || currentTab === item.id;
          const iconName = (active ? item.icon : `${item.icon}-outline`) as React.ComponentProps<typeof Ionicons>['name'];
          return (
            <TouchableOpacity
              key={item.id}
              testID={`admin-tab-${item.id}`}
              accessibilityRole="tab"
              accessibilityState={{ selected: active }}
              style={styles.navItem}
              activeOpacity={0.75}
              onPress={() => {
                if (pathname === item.path) return;
                router.replace(item.route);
              }}
            >
              <View style={[styles.iconWrap, active && styles.iconWrapActive]}>
                <Ionicons name={iconName} size={20} color={active ? "#fff" : '#6b7280'} />
              </View>
              <Text
                style={[
                  styles.navLabel,
                  active ? styles.navLabelActive : styles.navLabelInactive,
                ]}
                numberOfLines={1}
              >
                {item.label}
              </Text>
            </TouchableOpacity>
          );
        })}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  headerWrap: {
    backgroundColor: '#fff',
    paddingHorizontal: 16,
    paddingTop: 14,
    paddingBottom: 10,
    borderBottomWidth: 1,
    borderBottomColor: '#f3e8ff',
  },
  headerTop: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
  },
  backBtn: {
    width: 38,
    height: 38,
    borderRadius: 19,
    backgroundColor: '#f0e6ff',
    alignItems: 'center',
    justifyContent: 'center',
  },
  headerTitle: {
    flex: 1,
    fontSize: 19,
    fontWeight: '800',
    color: '#1f2937',
  },
  headerRight: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  logoutPill: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    backgroundColor: '#f8f5ff',
    borderWidth: 1,
    borderColor: '#d8b4fe',
    paddingHorizontal: 10,
    paddingVertical: 7,
    borderRadius: 18,
  },
  logoutText: {
    color: '#6F42C1',
    fontSize: 12,
    fontWeight: '700',
  },
  headerSub: {
    fontSize: 12,
    color: '#6b7280',
    marginTop: 6,
    marginLeft: 48,
  },
  navWrap: {
    width: '100%',
    backgroundColor: '#fff',
    borderTopWidth: 1,
    borderTopColor: '#ede9fe',
    ...Platform.select({
      ios: { shadowColor: '#6F42C1', shadowOpacity: 0.08, shadowOffset: { width: 0, height: -2 }, shadowRadius: 8 },
      android: { elevation: 10 },
      web: { boxShadow: '0 -2px 10px rgba(111,66,193,0.08)' } as ShadowStyle,
    }),
  },
  navBar: {
    flexDirection: 'row',
    height: 62,
    backgroundColor: '#fff',
    paddingHorizontal: 6,
    paddingTop: 6,
    paddingBottom: 4,
    justifyContent: 'space-around',
    alignItems: 'center',
  },
  navItem: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 3,
  },
  iconWrap: {
    width: 44,
    height: 28,
    borderRadius: 14,
    alignItems: 'center',
    justifyContent: 'center',
  },
  iconWrapActive: {
    backgroundColor: '#6F42C1',
  },
  navLabel: {
    fontSize: 11,
  },
  navLabelActive: {
    color: '#6F42C1',
    fontWeight: '800',
  },
  navLabelInactive: {
    color: '#6b7280',
    fontWeight: '600',
  },
});
