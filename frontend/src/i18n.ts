/** Fixed words on the screen. The assistant's own sentences come from the backend. */

export type Language = 'en' | 'ar'

export const directionOf = (language: Language) => (language === 'ar' ? 'rtl' : 'ltr')
export const otherLanguage = (language: Language): Language => (language === 'ar' ? 'en' : 'ar')

const TEXTS = {
  // Landing page
  demoBar: {
    en: 'Demo website. The clinic, doctors and patients are made up. Please do not enter real medical or personal details.',
    ar: 'موقع تجريبي. العيادة والأطباء والمرضى غير حقيقيين. يرجى عدم إدخال بيانات طبية أو شخصية حقيقية.',
  },
  clinicName: { en: 'CodeCelix Demo Clinic', ar: 'عيادة كودسيليكس التجريبية' },
  switchTo: { en: 'العربية', ar: 'English' },
  departments: { en: 'Departments', ar: 'الأقسام' },
  branches: { en: 'Branches', ar: 'الفروع' },
  heroTitle: { en: 'Book your doctor in one short chat', ar: 'احجز طبيبك في محادثة قصيرة' },
  heroText: {
    en: 'Tell our assistant what you need, in Arabic or English. It finds the right department, shows the free times and books your visit, day or night.',
    ar: 'أخبر مساعدنا بما تحتاجه، بالعربية أو الإنجليزية. يجد لك القسم المناسب ويعرض الأوقات المتاحة ويحجز موعدك في أي وقت.',
  },
  startChat: { en: 'Book in the chat', ar: 'احجز عبر المحادثة' },
  notDoctor: {
    en: 'The assistant does not diagnose or prescribe. In an emergency, call an ambulance.',
    ar: 'المساعد لا يشخص ولا يصف الأدوية. في الحالات الطارئة اتصل بالإسعاف.',
  },
  howTitle: { en: 'How it works', ar: 'كيف يعمل' },
  how1: { en: 'Say what you need', ar: 'اذكر ما تحتاجه' },
  how1Text: {
    en: 'Choose a symptom or a department, or type in your own words.',
    ar: 'اختر العرض أو القسم، أو اكتب بكلماتك.',
  },
  how2: { en: 'Pick a free time', ar: 'اختر وقتاً متاحاً' },
  how2Text: {
    en: 'We hold it for you for 5 minutes while you fill in your details.',
    ar: 'نحجزه لك مؤقتاً لمدة 5 دقائق حتى تكمل بياناتك.',
  },
  how3: { en: 'Get your reference', ar: 'استلم رقم الحجز' },
  how3Text: {
    en: 'Confirm once and your booking number appears right away.',
    ar: 'أكد مرة واحدة ويظهر رقم حجزك فوراً.',
  },
  departmentsText: {
    en: 'Departments differ by branch. The chat only shows what is available.',
    ar: 'تختلف الأقسام حسب الفرع، والمحادثة تعرض المتاح فقط.',
  },
  hours: {
    en: 'Saturday to Thursday, 9:00 AM to 5:00 PM',
    ar: 'السبت إلى الخميس، 9:00 صباحاً حتى 5:00 مساءً',
  },
  openMap: { en: 'Open map', ar: 'افتح الخريطة' },
  footer: {
    en: 'Internship demo by CodeCelix. Not a real clinic.',
    ar: 'مشروع تدريبي من كودسيليكس. ليست عيادة حقيقية.',
  },

  // Voice call
  callClinic: { en: 'Call the clinic', ar: 'اتصل بالعيادة' },
  callTitle: { en: 'Call with the clinic', ar: 'مكالمة مع العيادة' },
  callConnecting: { en: 'Connecting', ar: 'جارٍ الاتصال' },
  callLive: { en: 'Speak in English or Arabic', ar: 'تحدث بالعربية أو الإنجليزية' },
  callEnded: { en: 'The call has ended', ar: 'انتهت المكالمة' },
  callTime: { en: 'Length of the call', ar: 'مدة المكالمة' },
  allowMicrophone: {
    en: 'Please allow the microphone if the browser asks.',
    ar: 'اسمح باستخدام الميكروفون إذا طلب المتصفح ذلك.',
  },
  listen: { en: 'The assistant speaks first.', ar: 'سيبدأ المساعد بالكلام.' },
  you: { en: 'You', ar: 'أنت' },
  mute: { en: 'Mute', ar: 'كتم الصوت' },
  unmute: { en: 'Unmute', ar: 'إلغاء الكتم' },
  hangUp: { en: 'Hang up', ar: 'إنهاء المكالمة' },
  cancelCall: { en: 'Cancel', ar: 'إلغاء' },
  closeCall: { en: 'Close', ar: 'إغلاق' },
  continueInChat: { en: 'Continue in the chat', ar: 'المتابعة في المحادثة' },
  callHandoff: {
    en: 'Our staff have this conversation and will answer in the chat.',
    ar: 'وصلت هذه المحادثة إلى فريقنا، وسيردون عليك في المحادثة المكتوبة.',
  },
  noMicrophoneTitle: { en: 'No microphone', ar: 'لا يوجد ميكروفون' },
  noMicrophoneText: {
    en: 'The browser may not use the microphone. Allow it in the address bar and call again, or book in the chat.',
    ar: 'لا يمكن للمتصفح استخدام الميكروفون. اسمح به من شريط العنوان ثم اتصل مرة أخرى، أو احجز عبر المحادثة.',
  },
  callFailedTitle: { en: 'Calls are not available now', ar: 'المكالمات غير متاحة الآن' },
  callFailedText: {
    en: 'The call could not be started. The chat works and can do the same: book, answer questions and reach our staff.',
    ar: 'تعذر بدء المكالمة. المحادثة المكتوبة تعمل وتقدم الخدمة نفسها: الحجز والإجابة عن الأسئلة والتواصل مع فريقنا.',
  },
  callPrivacy: {
    en: 'AI voice, demo. Say made-up details only. An outside service (Vapi) turns speech into text.',
    ar: 'صوت آلي، نسخة تجريبية. اذكر بيانات وهمية فقط. خدمة خارجية (Vapi) تحول الكلام إلى نص.',
  },

  // Chat window
  openChat: { en: 'Chat with us', ar: 'تحدث معنا' },
  openChatUnread: { en: 'Chat with us, new message', ar: 'تحدث معنا، رسالة جديدة' },
  closeChat: { en: 'Close chat', ar: 'إغلاق المحادثة' },
  newChat: { en: 'New chat', ar: 'محادثة جديدة' },
  assistant: { en: 'Clinic assistant', ar: 'مساعد العيادة' },
  assistantStatus: { en: 'AI assistant, demo', ar: 'مساعد ذكي، نسخة تجريبية' },
  staffStatus: { en: 'Waiting for our staff', ar: 'بانتظار فريقنا' },
  staffHere: { en: 'Our staff are with you', ar: 'فريقنا معك الآن' },
  clinicStaff: { en: 'Clinic staff', ar: 'فريق العيادة' },
  offlineStatus: { en: 'No connection', ar: 'لا يوجد اتصال' },
  messages: { en: 'Messages', ar: 'الرسائل' },
  welcome: {
    en: "Hello! I am the clinic's virtual receptionist. I can book an appointment, note your symptoms or answer a question. How can I help?",
    ar: 'أهلاً وسهلاً! أنا موظف الاستقبال الافتراضي للعيادة. أقدر أحجز لك موعداً أو أسجل الأعراض أو أجاوب على سؤالك. كيف أقدر أساعدك؟',
  },
  book: { en: 'Book an appointment', ar: 'حجز موعد' },
  symptoms: { en: 'Describe symptoms', ar: 'وصف الأعراض' },
  faq: { en: 'Ask a question', ar: 'لدي سؤال' },
  staff: { en: 'Talk to staff', ar: 'التحدث مع موظف' },
  continueIn: { en: 'Continue in English', ar: 'المتابعة بالعربية' },
  typeMessage: { en: 'Type a message', ar: 'اكتب رسالة' },
  typeName: { en: 'First and last name', ar: 'الاسم الأول واسم العائلة' },
  typePhone: { en: 'Mobile number', ar: 'رقم الجوال' },
  typeId: { en: 'Made-up ID number', ar: 'رقم هوية وهمي' },
  send: { en: 'Send', ar: 'إرسال' },
  typing: { en: 'The assistant is typing', ar: 'المساعد يكتب' },
  privacy: {
    en: 'Demo: use made-up details only',
    ar: 'نسخة تجريبية: استخدم بيانات وهمية فقط',
  },

  // Progress
  stageReason: { en: 'Reason', ar: 'السبب' },
  stageDepartment: { en: 'Department', ar: 'القسم' },
  stageTime: { en: 'Time', ar: 'الموعد' },
  stageDetails: { en: 'Details', ar: 'البيانات' },
  stageConfirm: { en: 'Confirm', ar: 'التأكيد' },

  // Special situations
  emergencyTitle: { en: 'Call an ambulance now', ar: 'اتصل بالإسعاف الآن' },
  emergencyText: {
    en: 'Do not wait for a reply in this chat.',
    ar: 'لا تنتظر الرد في هذه المحادثة.',
  },
  call: { en: 'Call', ar: 'اتصل' },
  handoffTitle: { en: 'Our staff will reply here', ar: 'سيرد عليك فريقنا هنا' },
  handoffText: {
    en: 'The assistant is paused. You can add more details below.',
    ar: 'المساعد متوقف الآن. يمكنك إضافة تفاصيل في الأسفل.',
  },
  staffJoinedTitle: { en: 'You are chatting with our staff', ar: 'أنت تتحدث مع فريقنا الآن' },
  staffJoinedText: {
    en: 'The assistant is paused until they finish.',
    ar: 'المساعد متوقف حتى ينتهوا.',
  },
  slotTaken: { en: 'That time was just taken', ar: 'تم حجز هذا الوقت قبل لحظات' },
  policyActive: { en: 'Demo policy active', ar: 'الوثيقة التجريبية سارية' },
  policyInactive: { en: 'Demo policy not active', ar: 'الوثيقة التجريبية غير سارية' },
  held: { en: 'Time held for you', ar: 'الوقت محجوز لك مؤقتاً' },
  expiredTitle: { en: 'Your 5-minute hold has ended', ar: 'انتهت مدة الحجز المؤقت (5 دقائق)' },
  expiredText: {
    en: 'The time may still be free. Your details are kept.',
    ar: 'قد يكون الوقت ما زال متاحاً. بياناتك محفوظة.',
  },
  renew: { en: 'Hold it again', ar: 'احجز الوقت مؤقتاً مرة أخرى' },
  otherTime: { en: 'Choose another time', ar: 'اختيار وقت آخر' },
  slow: { en: 'Still working on it, one moment', ar: 'ما زلت أعمل على ذلك، لحظة من فضلك' },
  failed: { en: 'No answer came back.', ar: 'لم يصل أي رد.' },
  retry: { en: 'Try again', ar: 'حاول مرة أخرى' },
  offlineTitle: { en: 'We cannot reach the clinic', ar: 'تعذر الاتصال بالعيادة' },
  offlineText: {
    en: 'Trying to reconnect. Your message is kept and will be sent.',
    ar: 'نحاول إعادة الاتصال. رسالتك محفوظة وسيتم إرسالها.',
  },
  urgent: { en: 'Urgent? Call an ambulance:', ar: 'حالة عاجلة؟ اتصل بالإسعاف:' },

  // Appointment card
  checkDetails: { en: 'Check your details', ar: 'راجع بياناتك' },
  booked: { en: 'Appointment booked', ar: 'تم حجز الموعد' },
  reference: { en: 'Booking reference', ar: 'رقم الحجز' },
  copy: { en: 'Copy', ar: 'نسخ' },
  copied: { en: 'Copied', ar: 'تم النسخ' },
  patient: { en: 'Patient', ar: 'المريض' },
  phone: { en: 'Mobile', ar: 'الجوال' },
  nationalId: { en: 'ID', ar: 'الهوية' },
  insurance: { en: 'Insurance', ar: 'التأمين' },
  doctor: { en: 'Doctor', ar: 'الطبيب' },
  branch: { en: 'Branch', ar: 'الفرع' },
  time: { en: 'Time', ar: 'الموعد' },
  demoCheck: { en: 'Demo check, not real verification', ar: 'فحص تجريبي، ليس تحققاً حقيقياً' },
  arriveEarly: { en: 'Please arrive 10 minutes early.', ar: 'يرجى الوصول قبل الموعد بعشر دقائق.' },
} satisfies Record<string, Record<Language, string>>

export type TextKey = keyof typeof TEXTS

export const text = (key: TextKey, language: Language) => TEXTS[key][language]
