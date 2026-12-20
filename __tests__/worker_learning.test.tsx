import React from 'react';
import { fireEvent, render } from '@testing-library/react-native';
import WorkerLearning from '@/app/worker_learning';
import { learningApi } from '@/lib/learning';

jest.mock('@/lib/storage', () => ({ storage: { get: jest.fn(), set: jest.fn() } }));
jest.mock('expo-router', () => {
  const router = { replace: jest.fn() };
  return {
    useRouter: () => router,
    useFocusEffect: (cb: () => void) => jest.requireActual('react').useEffect(cb, [cb]),
    Stack: { Screen: () => null },
  };
});
jest.mock('@expo/vector-icons', () => ({ Ionicons: () => null }));
jest.mock('expo-av', () => ({ Video: () => null, ResizeMode: { CONTAIN: 'contain' } }));
jest.mock('@/lib/api', () => ({ getAuth: async () => ({ role: 'worker', token: 'test' }) }));
jest.mock('@/lib/learning', () => {
  const learningApi = jest.fn();
  return { ...jest.requireActual('@/lib/learning'), learningApi, loadDemand: () => learningApi('/demand') };
});

it('submits five option indexes and displays the server result before a retake', async () => {
  const api = jest.mocked(learningApi);
  api.mockResolvedValueOnce({ demo: false, location: 'Guntur', recommendations: [], areas: [] })
    .mockResolvedValueOnce({ name: 'Worker', profession: 'Plumber', rewards: [], coins: 0, certificates: [], lessons: [{
      profession: 'Plumber', level: 'Beginner', objectives: ['Identify pipes'], description: 'Pipes',
      domain: 'Repairs', title: 'Basics', skill: 'Plumbing', id: 42, revision: 7,
      attempts: [], seconds: 0, duration: 30, thumbnail: 'https://example.org/t.jpg',
      questions: Array.from({ length: 5 }, (_, i) => ({ prompt: 'Question ' + i, options: ['First', 'Second', 'Third', 'Fourth'],
        translations: {
          te: { prompt: 'ప్రశ్న ' + i, options: ['ఒకటి', 'రెండు', 'మూడు', 'నాలుగు'] },
          hi: { prompt: 'सवाल ' + i, options: ['एक', 'दो', 'तीन', 'चार'] },
        },
      })),
    }] })
    .mockResolvedValueOnce({ score: 3, percentage: 60, passed: true, correct: [1, 1, 1, 2, 2], explanations: [{ en: 'Explanation', hi: 'कारण', te: 'వివరణ' }], certificate_id: 'sample' });
  const screen = render(<WorkerLearning />);
  expect(await screen.findByText('Welcome, Worker', {}, { timeout: 10000 })).toBeTruthy();
  fireEvent.press(screen.getByText('Browse Telugu courses'));
  expect(screen.queryByText(/Demo/)).toBeNull();
  fireEvent.press(screen.getByText('Plumber'));
  fireEvent.press(screen.getByText('Basics'));
  fireEvent.press(screen.getByText('తెలుగు'));
  fireEvent.press(screen.getByText('క్విజ్ ప్రారంభించండి'));
  fireEvent.press(screen.getByText(/రెండు/));
  fireEvent.press(screen.getByText('हिन्दी'));
  expect(screen.getByText('सवाल 0')).toBeTruthy();
  expect(screen.getAllByRole('radio')[1].props.accessibilityState.checked).toBe(true);
  fireEvent.press(screen.getByText('अगला प्रश्न'));
  fireEvent.press(screen.getByText('English'));
  expect(screen.getByText('Question 2 of 5')).toBeTruthy();
  for (let i = 1; i < 5; i++) {
    fireEvent.press(screen.getByText(/Second/));
    fireEvent.press(screen.getByText(i === 4 ? 'Review answers' : 'Next question'));
  }
  expect(api).toHaveBeenCalledTimes(2);
  fireEvent.press(screen.getByText('हिन्दी'));
  fireEvent.press(screen.getByText('पुष्टि करके जमा करें'));
  expect(await screen.findByText('कारण')).toBeTruthy();
  fireEvent.press(screen.getByText('తెలుగు'));
  expect(screen.getByText('వివరణ')).toBeTruthy();
  fireEvent.press(screen.getByText('English'));
  expect(await screen.findByText(/Passed · 3\/5 · 60%/)).toBeTruthy();
  expect(api).toHaveBeenLastCalledWith('/lessons/42/attempts', 'POST',
    { revision: 7, answers: [1, 1, 1, 1, 1] });
  fireEvent.press(screen.getByText('Retake quiz'));
  expect(screen.getByText('Question 1 of 5')).toBeTruthy();
}, 45000);

it('opens the recommended course and omits practical booking controls', async () => {
  const api = jest.mocked(learningApi);
  const area = { area: 'Guntur', profession: 'Plumber', skill: 'Pipe fitting',
    count: 8, level: 'Medium', nearby: true, lesson_ids: [71] };
  api.mockResolvedValueOnce({ demo: false, location: 'Guntur', areas: [area], recommendations: [area] })
    .mockResolvedValueOnce({ name: 'Worker', profession: 'Plumber', rewards: [], coins: 0, certificates: [], lessons: [{
      id: 71, title: 'Pipe course', profession: 'Plumber', domain: 'Plumber', objectives: [], description: 'Fittings',
      duration: 60, attempts: [], seconds: 0, questions: [], thumbnail: 'https://example.org/t.jpg',
    }] });
  const screen = render(<WorkerLearning />);
  expect(await screen.findByText('Pipe fitting')).toBeTruthy();
  expect(screen.getByText(/MEDIUM DEMAND.*8 requests/)).toBeTruthy();
  expect(screen.getByText(/Guntur.*Plumber.*90 days/)).toBeTruthy();
  expect(screen.queryByText(/practical/i)).toBeNull();
  expect(screen.getByRole('header', { name: 'Learn skills in demand near you!' })).toBeTruthy();
  expect(screen.getByText('Discover which skills customers in your area need most and find courses to improve your chances of getting more work.')).toBeTruthy();
  fireEvent.press(screen.getByRole('button', { name: 'Explore Recommended Skills' }));
  expect(screen.getByText('Recommended Skills')).toBeTruthy();
  expect(screen.getByText('Pipe fitting')).toBeTruthy();
  fireEvent.press(screen.getByText('Explore lesson'));
  expect(screen.getByText('Lesson')).toBeTruthy();
  expect(screen.getByText('Pipe course')).toBeTruthy();
});

it('retries demand separately from quiz actions and explains insufficient data', async () => {
  const dashboard = { name: 'Worker', profession: 'Plumber', rewards: [], coins: 0, certificates: [], lessons: [] };
  jest.mocked(learningApi).mockRejectedValueOnce(new Error('Demand unavailable'))
    .mockResolvedValueOnce(dashboard)
    .mockResolvedValueOnce({ location: 'Guntur', recommendation_status: 'limited', recommendations: [], areas: [] })
    .mockResolvedValueOnce(dashboard);
  const screen = render(<WorkerLearning />);
  fireEvent.press(await screen.findByText('Retry recommendations'));
  expect(await screen.findByText(/Local demand data is limited/)).toBeTruthy();
  expect(screen.queryByText('Explore lesson')).toBeNull();
});
