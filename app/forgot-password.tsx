import { ui, useUiLanguage, localError } from '@/lib/ui';
import { resetPassword, sendOtp, verifyOtp } from '@/lib/auth-api';
import { getAuth } from '@/lib/api';
import { storage } from '@/lib/storage';
import { Ionicons } from '@expo/vector-icons';
import { Stack, useRouter } from 'expo-router';
import React, { useEffect, useRef, useState } from 'react';
import {
    ActivityIndicator,
    KeyboardAvoidingView,
    Platform,
    ScrollView,
    StyleSheet,
    Text,
    TextInput,
    TouchableOpacity,
    View,
} from 'react-native';

type Step = 'email' | 'otp' | 'password';

export default function ForgotPasswordScreen() {
  useUiLanguage();
  const router = useRouter();
  const [step, setStep] = useState<Step>('email');
  const [email, setEmail] = useState('');
  const [otp, setOtp] = useState('');
  const [resetToken, setResetToken] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState<{ type: 'error' | 'success'; text: string } | null>(null);

  // Post-success redirect is delayed so the success banner is visible; clear
  // the timer if the user navigates away before it fires.
  const redirectTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => {
    return () => {
      if (redirectTimer.current) clearTimeout(redirectTimer.current);
    };
  }, []);

  const notify = (type: 'error' | 'success', text: string) => setMessage({ type, text });

  async function handleSendOtp() {
    if (!email.trim()) return notify('error', 'Enter your registered email');
    setLoading(true);
    setMessage(null);
    try {
      await sendOtp(email);
      notify('success', "OTP sent to your email");
      setStep('otp');
    } catch (e: any) {
      notify('error', e.message || 'Could not send OTP');
    } finally {
      setLoading(false);
    }
  }

  async function handleVerifyOtp() {
    if (!otp.trim()) return notify('error', 'Enter the OTP from your email');
    setLoading(true);
    setMessage(null);
    try {
      const data = await verifyOtp(email, otp);
      if (!data.reset_token) throw new Error('Verification succeeded but no reset token was returned. Please try again.');
      setResetToken(data.reset_token);
      notify('success', 'OTP verified');
      setStep('password');
    } catch (e: any) {
      notify('error', e.message || 'Verification failed');
    } finally {
      setLoading(false);
    }
  }

  async function handleResetPassword() {
    if (!password || !confirmPassword) return notify('error', 'Enter both fields');
    if (password.length < 8) return notify('error', "Password must be at least 8 characters");
    if (password !== confirmPassword) return notify('error', "Passwords do not match");
    setLoading(true);
    setMessage(null);
    try {
      const result = await resetPassword(email, password, resetToken);

      // The new password is only stored server-side. If a session for this
      // email exists locally, drop any stale cached password from it — never
      // write the new plaintext password to storage.
      try {
        const auth = await getAuth();
        if (auth && 'password' in auth) {
          delete (auth as Record<string, unknown>).password;
          await storage.set('workmithra:auth', JSON.stringify(auth));
        }
      } catch {}

      const roles = result?.updated_roles || [];
      const successMsg =
        roles.includes('user') && roles.includes('worker')
          ? 'Password updated for both your Client and Worker accounts.'
          : roles.includes('user')
            ? 'Password updated for your Client account.'
            : roles.includes('worker')
              ? 'Password updated for your Worker account.'
              : result?.message || 'Password reset successful!';
      notify('success', successMsg);
      redirectTimer.current = setTimeout(() => router.replace('/login'), 1500);
    } catch (e: any) {
      notify('error', e.message || 'Reset failed');
    } finally {
      setLoading(false);
    }
  }

  return (
    <View style={styles.screen}>
      <Stack.Screen options={{ headerShown: false }} />
      {/* Same as ai-assistant: window pans, KAV 'padding' lifts inputs above the keyboard. */}
      <KeyboardAvoidingView behavior="padding" style={{ flex: 1 }}>
        <ScrollView contentContainerStyle={styles.scroll} showsVerticalScrollIndicator={false}>
          <TouchableOpacity accessibilityRole="button" onPress={() => router.back()} style={styles.backBtn}>
            <Ionicons name="arrow-back" size={22} color="#6F42C1" />
          </TouchableOpacity>

          <Text style={styles.title}>{ui("Forgot Password?")}</Text>
          <Text style={styles.subtitle}>{ui("We'll send a one-time code to your registered email.")}</Text>

          {message && (
            <View style={[styles.banner, message.type === 'error' ? styles.bannerError : styles.bannerSuccess]}>
              <Ionicons name={message.type === 'error' ? 'alert-circle' : 'checkmark-circle'} size={18} color="#fff" />
              <Text accessibilityLiveRegion="polite" style={styles.bannerText}>{localError(message.text)}</Text>
            </View>
          )}

          {/* Step 1: Email */}
          <View style={[styles.card, step !== 'email' && styles.cardDone]}>
            <Text style={styles.cardTitle}>{ui("1. Email")}</Text>
            <View style={styles.inputWrap}>
              <Ionicons name="mail-outline" size={18} color="#6c757d" />
              <TextInput
                style={styles.input}
                accessibilityLabel={ui("Email")} placeholder="you@example.com"
                placeholderTextColor="#adb5bd"
                value={email}
                onChangeText={setEmail}
                keyboardType="email-address"
                autoCapitalize="none"
                editable={step === 'email'}
              />
            </View>
            {step === 'email' && (
              <TouchableOpacity accessibilityRole="button" style={styles.primaryBtn} onPress={handleSendOtp} disabled={loading}>
                {loading ? <ActivityIndicator color="#fff" /> : <Text style={styles.primaryBtnText}>{ui("Send OTP")}</Text>}
              </TouchableOpacity>
            )}
          </View>

          {/* Step 2: OTP */}
          {step !== 'email' && (
            <View style={[styles.card, step === 'password' && styles.cardDone]}>
              <Text style={styles.cardTitle}>{ui("2. Enter OTP")}</Text>
              <View style={styles.inputWrap}>
                <Ionicons name="lock-open-outline" size={18} color="#6c757d" />
                <TextInput
                  style={styles.input}
                  accessibilityLabel={ui("6-digit code")} placeholder={ui("6-digit code")}
                  placeholderTextColor="#adb5bd"
                  value={otp}
                  onChangeText={setOtp}
                  keyboardType="number-pad"
                  maxLength={6}
                  editable={step === 'otp'}
                />
              </View>
              {step === 'otp' && (
                <View style={styles.row}>
                  <TouchableOpacity accessibilityRole="button" style={[styles.secondaryBtn, { flex: 1, marginRight: 8 }]} onPress={handleSendOtp} disabled={loading}>
                    <Text style={styles.secondaryBtnText}>{ui("Resend")}</Text>
                  </TouchableOpacity>
                  <TouchableOpacity accessibilityRole="button" style={[styles.primaryBtn, { flex: 1 }]} onPress={handleVerifyOtp} disabled={loading}>
                    {loading ? <ActivityIndicator color="#fff" /> : <Text style={styles.primaryBtnText}>{ui("Verify")}</Text>}
                  </TouchableOpacity>
                </View>
              )}
            </View>
          )}

          {/* Step 3: New password */}
          {step === 'password' && (
            <View style={styles.card}>
              <Text style={styles.cardTitle}>{ui("3. New Password")}</Text>
              <View style={styles.inputWrap}>
                <Ionicons name="lock-closed-outline" size={18} color="#6c757d" />
                <TextInput
                  style={styles.input}
                  accessibilityLabel={ui("New password")} placeholder={ui("New password")}
                  placeholderTextColor="#adb5bd"
                  secureTextEntry={!showPassword}
                  value={password}
                  onChangeText={setPassword}
                />
                <TouchableOpacity accessibilityRole="button" accessibilityLabel={ui(showPassword ? "Hide password" : "Show password")} onPress={() => setShowPassword(!showPassword)}>
                  <Ionicons name={showPassword ? 'eye-off-outline' : 'eye-outline'} size={18} color="#6c757d" />
                </TouchableOpacity>
              </View>
              <View style={styles.inputWrap}>
                <Ionicons name="shield-checkmark-outline" size={18} color="#6c757d" />
                <TextInput
                  style={styles.input}
                  accessibilityLabel={ui("Confirm new password")} placeholder={ui("Confirm new password")}
                  placeholderTextColor="#adb5bd"
                  secureTextEntry={!showPassword}
                  value={confirmPassword}
                  onChangeText={setConfirmPassword}
                />
              </View>
              <TouchableOpacity accessibilityRole="button" style={styles.primaryBtn} onPress={handleResetPassword} disabled={loading}>
                {loading ? <ActivityIndicator color="#fff" /> : <Text style={styles.primaryBtnText}>{ui("Reset Password")}</Text>}
              </TouchableOpacity>
            </View>
          )}
        </ScrollView>
      </KeyboardAvoidingView>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: '#fff' },
  scroll: { flexGrow: 1, padding: 20, paddingTop: 50 },
  backBtn: { width: 40, height: 40, borderRadius: 20, backgroundColor: '#f0e6ff', justifyContent: 'center', alignItems: 'center', marginBottom: 20 },
  title: { fontSize: 24, fontWeight: '800', color: '#212529', marginBottom: 6 },
  subtitle: { fontSize: 13, color: '#6c757d', marginBottom: 20 },
  banner: { flexDirection: 'row', alignItems: 'center', gap: 8, padding: 10, borderRadius: 10, marginBottom: 12 },
  bannerError: { backgroundColor: '#FF6B6B' },
  bannerSuccess: { backgroundColor: '#10b981' },
  bannerText: { color: '#fff', fontSize: 13, fontWeight: '600', flex: 1 },
  card: { backgroundColor: '#fafafa', borderRadius: 14, padding: 14, marginBottom: 12, borderWidth: 1, borderColor: '#eee' },
  cardDone: { opacity: 0.7 },
  cardTitle: { fontSize: 13, fontWeight: '800', color: '#6F42C1', marginBottom: 10 },
  inputWrap: { flexDirection: 'row', alignItems: 'center', backgroundColor: '#fff', borderWidth: 1, borderColor: '#e9ecef', borderRadius: 12, paddingHorizontal: 12, marginBottom: 10, gap: 8 },
  input: { flex: 1, paddingVertical: 12, fontSize: 14, color: '#212529' },
  primaryBtn: { backgroundColor: '#6F42C1', paddingVertical: 12, borderRadius: 12, alignItems: 'center', justifyContent: 'center' },
  primaryBtnText: { color: '#fff', fontWeight: '800', fontSize: 14 },
  secondaryBtn: { backgroundColor: '#f0e6ff', paddingVertical: 12, borderRadius: 12, alignItems: 'center', justifyContent: 'center' },
  secondaryBtnText: { color: '#6F42C1', fontWeight: '700', fontSize: 14 },
  row: { flexDirection: 'row' },
});
