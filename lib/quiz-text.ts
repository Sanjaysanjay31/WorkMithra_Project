export const languages = { en: 'English', te: 'తెలుగు', hi: 'हिन्दी' };
export type Language = keyof typeof languages;

export const quizText = {
  en: {
    language: 'Quiz language', instructions: 'Optional quiz · 5 questions · 1 mark each · Pass with 3 correct answers. Retake anytime.',
    history: 'My Learning', start: 'Start quiz', retake: 'Retake quiz', pass: 'Passed', fail: 'Not passed',
    certificate: 'View certificate', review: 'Answer review', yours: 'Your answer', right: 'Correct answer',
    question: (n: number) => `Question ${n} of 5`, choose: 'Select one answer.',
    next: 'Next question', previous: 'Previous question', lesson: 'Back to lesson',
    check: 'Review answers', confirm: 'Submit these five answers?', edit: 'Edit',
    busy: 'Checking…', submit: 'Confirm and submit', error: 'Could not submit. Check your connection or reopen the lesson if it changed.',
  },
  te: {
    language: 'క్విజ్ భాష', instructions: 'క్విజ్ ఐచ్ఛికం · 5 ప్రశ్నలు · ఒక్కొక్కటి 1 మార్కు · 3 సరైన సమాధానాలతో ఉత్తీర్ణత. మళ్లీ ప్రయత్నించవచ్చు.',
    history: 'నా అభ్యాసం', start: 'క్విజ్ ప్రారంభించండి', retake: 'మళ్లీ ప్రయత్నించండి', pass: 'ఉత్తీర్ణత', fail: 'ఉత్తీర్ణత సాధించలేదు',
    certificate: 'ధ్రువపత్రం చూడండి', review: 'సమాధానాల సమీక్ష', yours: 'మీ సమాధానం', right: 'సరైన సమాధానం',
    question: (n: number) => `ప్రశ్న ${n} / 5`, choose: 'ఒక సమాధానాన్ని ఎంచుకోండి.',
    next: 'తదుపరి ప్రశ్న', previous: 'మునుపటి ప్రశ్న', lesson: 'పాఠానికి తిరిగి వెళ్లండి',
    check: 'సమాధానాలు పరిశీలించండి', confirm: 'ఈ ఐదు సమాధానాలు సమర్పించాలా?', edit: 'మార్చండి',
    busy: 'పరిశీలిస్తున్నాం…', submit: 'నిర్ధారించి సమర్పించండి', error: 'సమర్పించలేకపోయాం. కనెక్షన్ తనిఖీ చేయండి లేదా పాఠం మారితే మళ్లీ తెరవండి.',
  },
  hi: {
    language: 'क्विज़ की भाषा', instructions: 'वैकल्पिक क्विज़ · 5 प्रश्न · प्रत्येक का 1 अंक · पास होने के लिए 3 सही उत्तर चाहिए। फिर से प्रयास कर सकते हैं।',
    history: 'मेरी पढ़ाई', start: 'क्विज़ शुरू करें', retake: 'फिर से प्रयास करें', pass: 'उत्तीर्ण', fail: 'अनुत्तीर्ण',
    certificate: 'प्रमाणपत्र देखें', review: 'उत्तर समीक्षा', yours: 'आपका उत्तर', right: 'सही उत्तर',
    question: (n: number) => `प्रश्न ${n} / 5`, choose: 'एक उत्तर चुनें।',
    next: 'अगला प्रश्न', previous: 'पिछला प्रश्न', lesson: 'पाठ पर लौटें',
    check: 'उत्तर जाँचें', confirm: 'क्या ये पाँच उत्तर जमा करें?', edit: 'बदलें',
    busy: 'जाँच जारी है…', submit: 'पुष्टि करके जमा करें', error: 'उत्तर जमा नहीं हुए। कनेक्शन जाँचें या बदला हुआ पाठ फिर से खोलें।',
  },
};
