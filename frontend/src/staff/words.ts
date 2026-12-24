import type { Language } from '../i18n'

/** Fixed words of the dashboard. Kept apart from i18n.ts, so patients do not download them. */
const WORDS = {
  title: { en: 'Staff dashboard', ar: 'لوحة الموظفين' },
  demo: { en: 'Demo, made-up patients', ar: 'نسخة تجريبية، مرضى غير حقيقيين' },
  switchTo: { en: 'العربية', ar: 'English' },

  // Login
  name: { en: 'Name', ar: 'الاسم' },
  password: { en: 'Password', ar: 'كلمة المرور' },
  logIn: { en: 'Log in', ar: 'تسجيل الدخول' },
  logOut: { en: 'Log out', ar: 'تسجيل الخروج' },
  wrongLogin: { en: 'Wrong name or password.', ar: 'الاسم أو كلمة المرور غير صحيحة.' },
  blocked: {
    en: 'Too many attempts. Wait one minute and try again.',
    ar: 'محاولات كثيرة. انتظر دقيقة ثم حاول مرة أخرى.',
  },
  noServer: {
    en: 'The server cannot be reached. Trying again.',
    ar: 'تعذر الاتصال بالخادم. نحاول مرة أخرى.',
  },

  // Chat list
  chats: { en: 'Chats', ar: 'المحادثات' },
  waitingTitle: { en: 'Waiting for staff', ar: 'بانتظار الموظفين' },
  nobodyWaits: { en: 'Nobody is waiting', ar: 'لا أحد ينتظر' },
  nobodyWaitsText: {
    en: 'New chats appear here by themselves.',
    ar: 'تظهر المحادثات الجديدة هنا تلقائياً.',
  },
  endedTitle: { en: 'Ended in the last 24 hours', ar: 'انتهت خلال آخر 24 ساعة' },
  unknownPatient: { en: 'Name not given', ar: 'لم يذكر الاسم' },
  waiting: { en: 'Waiting', ar: 'ينتظر' },
  you: { en: 'You', ar: 'أنت' },
  newMessage: { en: 'New message', ar: 'رسالة جديدة' },
  emergency: { en: 'Emergency', ar: 'حالة طارئة' },
  patient_request: { en: 'Asked for a person', ar: 'طلب التحدث مع موظف' },
  low_confidence: { en: 'AI was not sure', ar: 'المساعد غير متأكد' },
  change_booking: { en: 'Change a booking', ar: 'تعديل موعد' },
  returned_to_ai: { en: 'Back to the AI', ar: 'أعيدت إلى المساعد' },
  closed: { en: 'Closed', ar: 'أغلقت' },
  timeout: { en: 'Timed out', ar: 'انتهت المهلة' },
  unanswered: { en: 'No staff reply', ar: 'بدون رد من الموظفين' },

  // Emergency alert
  emergencyWaiting: { en: 'An emergency is waiting', ar: 'حالة طارئة بانتظارك' },
  openIt: { en: 'Open', ar: 'افتح' },
  soundOn: { en: 'Turn on alert sound', ar: 'تشغيل صوت التنبيه' },

  // One chat
  chooseChat: { en: 'Choose a chat', ar: 'اختر محادثة' },
  chooseChatText: {
    en: 'The transcript and the patient details open here.',
    ar: 'تظهر المحادثة وبيانات المريض هنا.',
  },
  patient: { en: 'Patient', ar: 'المريض' },
  ai: { en: 'AI assistant', ar: 'المساعد الذكي' },
  take: { en: 'Take this chat', ar: 'استلام المحادثة' },
  takeText: {
    en: 'The AI is silent. Take the chat to answer the patient.',
    ar: 'المساعد متوقف. استلم المحادثة للرد على المريض.',
  },
  takeOver: { en: 'Take over', ar: 'استلام بدلاً منه' },
  hasThisChat: { en: 'has this chat', ar: 'لديه هذه المحادثة' },
  takeOverTitle: { en: 'Take this chat over?', ar: 'استلام هذه المحادثة؟' },
  takeOverText: {
    en: 'The other staff member can then no longer answer here.',
    ar: 'لن يتمكن الموظف الآخر من الرد هنا بعد ذلك.',
  },
  giveBack: { en: 'Back to AI', ar: 'إعادة إلى المساعد' },
  close: { en: 'Close chat', ar: 'إغلاق المحادثة' },
  cancel: { en: 'Cancel', ar: 'إلغاء' },
  endEmergencyTitle: { en: 'End this emergency?', ar: 'إنهاء هذه الحالة الطارئة؟' },
  endEmergencyText: {
    en: 'Only do this when the patient has help. The alert goes away for all staff.',
    ar: 'افعل ذلك فقط بعد حصول المريض على المساعدة. سيختفي التنبيه لدى جميع الموظفين.',
  },
  typeReply: { en: 'Write to the patient', ar: 'اكتب للمريض' },
  send: { en: 'Send', ar: 'إرسال' },
  withAi: { en: 'The AI has this chat now.', ar: 'المحادثة مع المساعد الآن.' },
  isClosed: { en: 'This chat is closed.', ar: 'هذه المحادثة مغلقة.' },

  voice: { en: 'Voice', ar: 'مكالمة' },

  // WhatsApp
  whatsapp: { en: 'WhatsApp', ar: 'واتساب' },
  delivery_pending: { en: 'Sending', ar: 'جارٍ الإرسال' },
  delivery_sent: { en: 'Sent', ar: 'أُرسلت' },
  delivery_delivered: { en: 'Delivered', ar: 'وصلت' },
  delivery_read: { en: 'Read', ar: 'قُرئت' },
  delivery_failed: { en: 'Not delivered', ar: 'لم تصل' },
  sendAgain: { en: 'Send again', ar: 'إعادة الإرسال' },
  why_190: { en: 'the WhatsApp token has expired', ar: 'انتهت صلاحية رمز واتساب' },
  why_131030: {
    en: 'this number is not on the test list in Meta',
    ar: 'الرقم غير مضاف إلى قائمة الاختبار في Meta',
  },
  why_131026: { en: 'this phone cannot receive it', ar: 'لا يمكن لهذا الهاتف استلامها' },
  why_131047: { en: 'the 24 hours are over', ar: 'انتهت مهلة 24 ساعة' },
  why_131056: { en: 'too many messages at once', ar: 'رسائل كثيرة في وقت قصير' },
  why_no_connection: { en: 'no internet connection', ar: 'لا يوجد اتصال بالإنترنت' },
  why_no_answer: {
    en: 'WhatsApp did not answer, so it may have arrived',
    ar: 'لم يرد واتساب، وربما وصلت الرسالة',
  },
  why_outdated: {
    en: 'the visit was cancelled, moved or has started',
    ar: 'الموعد أُلغي أو تغيّر أو بدأ',
  },
  why_window_closed: {
    en: 'the patient last wrote more than 24 hours before, and a template may cost money',
    ar: 'آخر رسالة من المريض قبل أكثر من 24 ساعة، وقد يكون القالب مدفوعاً',
  },
  errorCode: { en: 'error', ar: 'خطأ' },
  windowClosed: {
    en: 'The patient last wrote more than 24 hours ago, so WhatsApp allows no reply. You can answer when they write again.',
    ar: 'آخر رسالة من المريض قبل أكثر من 24 ساعة، ولا يسمح واتساب بالرد. يمكنك الرد عندما يكتب مرة أخرى.',
  },
  whatsappExpired: {
    en: 'WhatsApp is not sending: the token has expired. Put a new one in .env and restart the server.',
    ar: 'واتساب لا يرسل: انتهت صلاحية الرمز. ضع رمزاً جديداً في ملف ‎.env ثم أعد تشغيل الخادم.',
  },
  whatsappBroken: {
    en: 'WhatsApp is not sending. Check the settings in Meta. Error',
    ar: 'واتساب لا يرسل. راجع الإعدادات في Meta. خطأ',
  },
  tunnelDown: {
    en: 'WhatsApp messages and calls do not arrive: the public address has stopped. Click Start Clinic Demo again.',
    ar: 'رسائل واتساب والمكالمات لا تصل: توقف العنوان العام. شغّل Start Clinic Demo مرة أخرى.',
  },

  // Errors
  WINDOW_CLOSED: {
    en: 'WhatsApp allows a reply only within 24 hours after the patient wrote.',
    ar: 'يسمح واتساب بالرد خلال 24 ساعة فقط من آخر رسالة للمريض.',
  },
  TAKEN: { en: 'Someone else has this chat:', ar: 'المحادثة لدى موظف آخر:' },
  NOT_TAKEN: { en: 'Take this chat first.', ar: 'استلم المحادثة أولاً.' },
  CHAT_ENDED: {
    en: 'This chat is no longer waiting for staff.',
    ar: 'لم تعد هذه المحادثة بانتظار الموظفين.',
  },
  CHAT_NOT_FOUND: { en: 'This chat does not exist.', ar: 'هذه المحادثة غير موجودة.' },
  CHAT_BUSY: {
    en: 'The patient is writing right now. Please try again.',
    ar: 'المريض يكتب الآن. حاول مرة أخرى.',
  },
  NEW_EMERGENCY: {
    en: 'A new emergency message has just arrived. Read it first.',
    ar: 'وصلت رسالة طارئة جديدة الآن. اقرأها أولاً.',
  },
  failed: { en: 'That did not work. Please try again.', ar: 'لم ينجح ذلك. حاول مرة أخرى.' },

  // Patient details
  details: { en: 'Patient details', ar: 'بيانات المريض' },
  phone: { en: 'Mobile', ar: 'الجوال' },
  show: { en: 'Show', ar: 'إظهار' },
  hide: { en: 'Hide', ar: 'إخفاء' },
  nationalId: { en: 'ID', ar: 'الهوية' },
  insurance: { en: 'Insurance', ar: 'التأمين' },
  policy: { en: 'Policy', ar: 'الوثيقة' },
  symptoms: { en: 'Symptoms', ar: 'الأعراض' },
  duration: { en: 'Since', ar: 'المدة' },
  age: { en: 'For', ar: 'لمن' },
  department: { en: 'Department', ar: 'القسم' },
  branch: { en: 'Branch', ar: 'الفرع' },
  language: { en: 'Language', ar: 'اللغة' },
  en: { en: 'English', ar: 'الإنجليزية' },
  ar: { en: 'Arabic', ar: 'العربية' },
  bookedHere: { en: 'Booked in this chat', ar: 'حجز في هذه المحادثة' },
  nothingYet: { en: 'The patient gave no details yet.', ar: 'لم يقدم المريض أي بيانات بعد.' },

  // Appointments
  appointments: { en: 'Appointments', ar: 'المواعيد' },
  localTimes: {
    en: 'Today and later, in the local time of each branch',
    ar: 'اليوم وما بعده، بالتوقيت المحلي لكل فرع',
  },
  noAppointments: { en: 'No appointments from today on.', ar: 'لا توجد مواعيد من اليوم فصاعداً.' },
  today: { en: 'Today', ar: 'اليوم' },
  time: { en: 'Time', ar: 'الوقت' },
  doctor: { en: 'Doctor', ar: 'الطبيب' },
  reference: { en: 'Reference', ar: 'رقم الحجز' },
  status: { en: 'Status', ar: 'الحالة' },
  booked: { en: 'Booked', ar: 'محجوز' },
  confirmed: { en: 'Confirmed', ar: 'مؤكد' },
  completed: { en: 'Completed', ar: 'مكتمل' },
  no_show: { en: 'No show', ar: 'لم يحضر' },

  // Reminders
  reminders: { en: 'WhatsApp reminders', ar: 'تذكيرات واتساب' },
  reminder_24h: { en: '24 h', ar: '24 س' },
  reminder_2h: { en: '2 h', ar: '2 س' },
  reminder_planned: { en: 'planned for', ar: 'مقرر' },
  reminder_waiting: { en: 'waiting', ar: 'بالانتظار' },
  reminder_missed: { en: 'not sent: it was too late', ar: 'لم يُرسل: فات وقته' },
  reminder_skipped: { en: 'not sent', ar: 'لم يُرسل' },
  noReminders: { en: 'None', ar: 'لا يوجد' },
  remindersDemo: {
    en: 'Demo mode: reminders come 1 and 2 minutes after booking, not 24 and 2 hours before the visit.',
    ar: 'وضع العرض: تصل التذكيرات بعد دقيقة ودقيقتين من الحجز، وليس قبل الموعد بـ 24 ساعة وساعتين.',
  },
  n8nQuiet: {
    en: 'No reminders are being sent: n8n has not called for 5 minutes.',
    ar: 'لا تُرسل التذكيرات: لم يتصل n8n منذ 5 دقائق.',
  },
} satisfies Record<string, Record<Language, string>>

export type WordKey = keyof typeof WORDS

export const word = (key: WordKey, language: Language) => WORDS[key][language]
export const isWord = (key: string): key is WordKey => key in WORDS

/** Why a WhatsApp message was not sent: Meta's error number, or one of our own words. */
export function reasonOf(code: string | null, language: Language): string {
  const key = `why_${code}`
  return isWord(key) ? word(key, language) : `${word('errorCode', language)} ${code ?? '?'}`
}

/** Latin digits in both languages, the same as in the chat. */
const locale = (language: Language) => (language === 'ar' ? 'ar-AE-u-nu-latn' : 'en-GB')

export function timeOf(moment: string, language: Language, timeZone?: string): string {
  const format = { hour: 'numeric', minute: '2-digit', hour12: true, timeZone } as const
  return new Intl.DateTimeFormat(locale(language), format).format(new Date(moment))
}

export function dayOf(moment: string, language: Language, timeZone?: string): string {
  const format = { weekday: 'long', day: 'numeric', month: 'long', timeZone } as const
  return new Intl.DateTimeFormat(locale(language), format).format(new Date(moment))
}

/** For example "under 1 min", "12 min" or "1 h 5 min". */
export function waitingTime(seconds: number, language: Language): string {
  const [hour, minute] = language === 'ar' ? ['س', 'د'] : ['h', 'min']
  const minutes = Math.floor(seconds / 60)
  if (minutes < 1) return language === 'ar' ? 'أقل من دقيقة' : 'under 1 min'
  if (minutes < 60) return `${minutes} ${minute}`
  return `${Math.floor(minutes / 60)} ${hour} ${minutes % 60} ${minute}`
}
