"""Every sentence a patient can see, in English and simple Gulf-friendly Arabic."""

from datetime import date, datetime

from app.models import Channel, Language

EN, AR = Language.ENGLISH, Language.ARABIC

# Ambulance numbers, checked on official sites on 2026-12-24:
# UAE https://u.ae (Handling emergencies), Saudi Arabia https://srca.org.sa/en/contact-us/,
# Qatar https://hamad.qa (Ambulance Service).
AMBULANCE = {
    "AE": {EN: "UAE 998", AR: "الإمارات 998"},
    "SA": {EN: "Saudi Arabia 997", AR: "السعودية 997"},
    "QA": {EN: "Qatar 999", AR: "قطر 999"},
}

TEXTS = {
    "emergency": {
        EN: "This may be an emergency. Please call an ambulance now: {numbers}.",
        AR: "قد تكون هذه حالة طارئة. اتصل بالإسعاف الآن: {numbers}.",
    },
    "emergency_self_harm": {
        EN: "You are not alone. Please stay with someone you trust until help arrives.",
        AR: "لست وحدك. ابقَ مع شخص تثق به حتى تصل المساعدة.",
    },
    "emergency_staff_alerted": {
        EN: "I have alerted our staff. Do not wait for a reply here before you call.",
        AR: "أبلغت فريقنا. لا تنتظر الرد هنا قبل الاتصال.",
    },
    "greeting": {
        EN: "Hello! I am the clinic's virtual receptionist. I can answer questions about the "
        "clinic, note your symptoms and book an appointment. How can I help?",
        AR: "أهلاً وسهلاً! أنا موظف الاستقبال الافتراضي للعيادة. أقدر أجاوب على أسئلتك، وأسجل "
        "الأعراض، وأحجز لك موعداً. كيف أقدر أساعدك؟",
    },
    "thanks": {
        EN: "You are welcome! Is there anything else I can help with?",
        AR: "العفو! هل تحتاج أي مساعدة أخرى؟",
    },
    "other": {
        EN: "I can only help with this clinic: questions, symptoms and appointments.",
        AR: "أقدر أساعدك في أمور العيادة فقط: الأسئلة والأعراض والمواعيد.",
    },
    "unknown_question": {
        EN: "I do not have that information. Would you like to talk to our staff?",
        AR: "ليست لدي هذه المعلومة. هل تريد التحدث مع فريقنا؟",
    },
    "llm_unavailable": {
        EN: "Sorry, I could not process that just now. Would you like to talk to our staff? "
        "If this is urgent, call an ambulance: {numbers}.",
        AR: "عذراً، لم أتمكن من معالجة رسالتك الآن. هل تريد التحدث مع فريقنا؟ "
        "إذا كانت الحالة عاجلة فاتصل بالإسعاف: {numbers}.",
    },
    "handoff_patient_request": {
        EN: "I am passing this chat to our staff. They will reply here.",
        AR: "سأحول المحادثة إلى فريقنا، وسيردون عليك هنا.",
    },
    "handoff_low_confidence": {
        EN: "I want to be sure you get the right help, so I am passing this chat to our staff. "
        "They will reply here.",
        AR: "حتى تحصل على المساعدة الصحيحة، سأحول المحادثة إلى فريقنا، وسيردون عليك هنا.",
    },
    "handoff_change_booking": {
        EN: "Our staff will help you with your booking. I am passing this chat to them.",
        AR: "سيساعدك فريقنا في أمر الحجز. سأحول المحادثة إليهم.",
    },
    "assistant_is_back": {
        EN: "The clinic assistant is back in this chat.",
        AR: "عاد مساعد العيادة إلى هذه المحادثة.",
    },
    "closed_by_staff": {
        EN: "Our staff have closed this chat. If you need anything else, just write here.",
        AR: "أغلق فريقنا هذه المحادثة. إذا احتجت أي شيء آخر فاكتب هنا.",
    },
    "stopped": {
        EN: "All right, I have stopped this booking. How else can I help?",
        AR: "تمام، أوقفت هذا الحجز. كيف أقدر أساعدك؟",
    },
    "old_button": {
        EN: "That button is no longer active.",
        AR: "هذا الزر لم يعد فعالاً.",
    },
    "how_can_i_help": {EN: "How can I help?", AR: "كيف أقدر أساعدك؟"},
    "ask_symptom": {
        EN: "What is the problem? Choose one, or type it in your own words.",
        AR: "ما المشكلة؟ اختر من القائمة أو اكتبها بكلماتك.",
    },
    "describe_symptom": {
        EN: "Please describe what you feel in a few words.",
        AR: "صف لي ما تشعر به بكلمات قليلة.",
    },
    "ask_faq": {
        EN: "What would you like to know? You can also type your own question.",
        AR: "ماذا تريد أن تعرف؟ يمكنك أيضاً كتابة سؤالك.",
    },
    "ask_duration": {
        EN: "I am sorry you are not feeling well. How long have you had this?",
        AR: "سلامتك. منذ متى وأنت تشعر بهذا؟",
    },
    "ask_age": {EN: "Who is the patient?", AR: "من هو المريض؟"},
    "routing": {
        EN: "Our {specialty} department can see you. This is not a diagnosis; the doctor will "
        "examine you.",
        AR: "يمكن لقسم {specialty} استقبالك. هذا ليس تشخيصاً، والطبيب هو من سيفحصك.",
    },
    "ask_specialty": {EN: "Which department do you need?", AR: "أي قسم تحتاج؟"},
    "ask_branch": {EN: "Which branch suits you?", AR: "أي فرع يناسبك؟"},
    "not_at_branch": {
        EN: "{specialty} is not available at {branch}.",
        AR: "{specialty} غير متوفر في {branch}.",
    },
    "ask_day": {EN: "Which day suits you?", AR: "أي يوم يناسبك؟"},
    "no_slots": {
        EN: "There are no free times at {branch} right now.",
        AR: "لا توجد مواعيد متاحة حالياً في {branch}.",
    },
    "ask_time": {
        EN: "These times are free on {day}. Which one would you like?",
        AR: "هذه الأوقات المتاحة يوم {day}. أي وقت تفضل؟",
    },
    "held": {
        EN: "I am holding this time for you for 5 minutes.",
        AR: "حجزت لك هذا الوقت مؤقتاً لمدة 5 دقائق.",
    },
    "ask_name": {
        EN: "What is the patient's full name? "
        '(Demo: please use a made-up name. Type "cancel" to stop.)',
        AR: 'ما الاسم الكامل للمريض؟ (نسخة تجريبية: استخدم اسماً وهمياً. اكتب "إلغاء" للتوقف.)',
    },
    "ask_phone": {
        EN: "What is your mobile number? (Demo: please use a made-up number.)",
        AR: "ما رقم الجوال؟ (نسخة تجريبية: استخدم رقماً وهمياً.)",
    },
    "ask_national_id": {
        EN: "What is the patient's {id_name}? (Demo: use a made-up number. Only the format is "
        "checked, and only the last 4 digits are saved.)",
        AR: "ما {id_name} للمريض؟ (نسخة تجريبية: استخدم رقماً وهمياً. نتحقق من الصيغة فقط، "
        "ونحفظ آخر 4 أرقام فقط.)",
    },
    "ask_insurance": {
        EN: "Does the patient have insurance? (Demo: these companies are made up.)",
        AR: "هل لدى المريض تأمين؟ (نسخة تجريبية: هذه الشركات وهمية.)",
    },
    "ask_insurance_number": {
        EN: "What is the policy number? It looks like DEMO-12345678. "
        "(Demo check: no real insurer is contacted.)",
        AR: "ما رقم وثيقة التأمين؟ مثال: DEMO-12345678. "
        "(فحص تجريبي: لا نتواصل مع أي شركة تأمين حقيقية.)",
    },
    "self_pay": {EN: "Self-pay", AR: "دفع ذاتي (بدون تأمين)"},
    "insurance_active": {
        EN: "Demo check passed: this policy is active.",
        AR: "نجح الفحص التجريبي: وثيقة التأمين سارية.",
    },
    "insurance_inactive": {
        EN: "Demo check: this policy is not active. You can try another one or pay yourself.",
        AR: "الفحص التجريبي: وثيقة التأمين غير سارية. يمكنك تجربة وثيقة أخرى أو الدفع بنفسك.",
    },
    "invalid_name": {
        EN: "Please type a first and last name, using letters only.",
        AR: "اكتب الاسم الأول واسم العائلة بالحروف فقط.",
    },
    "invalid_phone": {
        EN: "That does not look like a full mobile number.",
        AR: "يبدو أن رقم الجوال غير مكتمل.",
    },
    "invalid_national_id": {
        EN: "That number does not have the right format for this ID.",
        AR: "هذا الرقم لا يطابق صيغة الهوية المطلوبة.",
    },
    "invalid_insurance": {
        EN: "Please choose one of the options.",
        AR: "اختر أحد الخيارات من فضلك.",
    },
    "invalid_insurance_number": {
        EN: "That does not look like a demo policy number.",
        AR: "هذا لا يشبه رقم وثيقة تجريبية.",
    },
    "ask_confirm": {
        EN: "Please check:\n{name}, {phone}\nID: {national_id}\nInsurance: {insurance}\n"
        "{doctor}, {branch}\n{time}\nShall I book it?",
        AR: "يرجى التأكد:\n{name}، {phone}\nالهوية: {national_id}\nالتأمين: {insurance}\n"
        "{doctor}، {branch}\n{time}\nهل أؤكد الحجز؟",
    },
    "booked": {
        EN: "Your appointment is booked. Reference: {reference}\n{doctor}, {branch}\n{time}\n"
        "Map: {map}\nPlease arrive 10 minutes early.",
        AR: "تم حجز موعدك. رقم الحجز: {reference}\n{doctor}، {branch}\n{time}\n"
        "الموقع: {map}\nيرجى الوصول قبل الموعد بعشر دقائق.",
    },
    # Only on WhatsApp
    "booked_whatsapp": {
        EN: "Your appointment is booked. Reference: {reference}\n{doctor}, {branch}\n{time}\n"
        "Please arrive 10 minutes early.",
        AR: "تم حجز موعدك. رقم الحجز: {reference}\n{doctor}، {branch}\n{time}\n"
        "يرجى الوصول قبل الموعد بعشر دقائق.",
    },
    "add_to_calendar": {
        EN: "Add this appointment to your Google Calendar.",
        AR: "أضف هذا الموعد إلى تقويم Google.",
    },
    "calendar_title": {EN: "Appointment: {branch}", AR: "موعد: {branch}"},
    "calendar_details": {
        EN: "Booking reference: {reference}. Please arrive 10 minutes early. (Demo)",
        AR: "رقم الحجز: {reference}. يرجى الوصول قبل الموعد بعشر دقائق. (نسخة تجريبية)",
    },
    "city_centre": {
        EN: "Demo clinic: this pin only shows the city",
        AR: "عيادة تجريبية: الموقع يوضح المدينة فقط",
    },
    "ask_visit": {
        EN: "Which appointment do you want to change?",
        AR: "أي موعد تريد تغييره؟",
    },
    "ask_change": {
        EN: "Your appointment {reference}:\n{doctor}, {branch}\n{time}\nWhat would you like to do?",
        AR: "موعدك {reference}:\n{doctor}، {branch}\n{time}\nماذا تريد أن تفعل؟",
    },
    "ask_cancel": {
        EN: "Cancel this appointment?\n{doctor}, {branch}\n{time}\nReference: {reference}",
        AR: "هل تريد إلغاء هذا الموعد؟\n{doctor}، {branch}\n{time}\nرقم الحجز: {reference}",
    },
    "ask_move": {
        EN: "Change your appointment?\nOld time: {old_time}\nNew time: {time}\n{doctor}, {branch}",
        AR: "هل تريد تغيير موعدك؟\nالوقت القديم: {old_time}\nالوقت الجديد: {time}\n"
        "{doctor}، {branch}",
    },
    "cancelled": {
        EN: "Your appointment {reference} is cancelled. If it is in your calendar, please delete "
        "it there.",
        AR: "تم إلغاء موعدك {reference}. إذا أضفته إلى تقويمك فاحذفه من هناك.",
    },
    "moved": {
        EN: "Your appointment is changed. The reference stays {reference}.\n{doctor}, {branch}\n"
        "{time}\nIf the old time is in your calendar, please delete it there.",
        AR: "تم تغيير موعدك. رقم الحجز لم يتغير: {reference}\n{doctor}، {branch}\n{time}\n"
        "إذا كان الوقت القديم في تقويمك فاحذفه من هناك.",
    },
    "kept": {
        EN: "All right, your appointment has not changed.",
        AR: "تمام، موعدك كما هو ولم يتغير.",
    },
    "no_bookings": {
        EN: "I found no coming appointment that was booked from this WhatsApp number.",
        AR: "لم أجد موعداً قادماً محجوزاً من رقم الواتساب هذا.",
    },
    "booking_not_found": {
        EN: "This WhatsApp number has no coming appointment with that reference. If you booked in "
        "another way, our staff can help.",
        AR: "لا يوجد موعد قادم بهذا الرقم محجوز من رقم الواتساب هذا. إذا حجزت بطريقة أخرى "
        "فيمكن لفريقنا مساعدتك.",
    },
    "booking_gone": {
        EN: "This appointment can no longer be changed here.",
        AR: "لم يعد بالإمكان تغيير هذا الموعد هنا.",
    },
    "reminder": {
        EN: "Reminder: {name} has an appointment.\n{doctor}, {branch}\n{time}\n"
        "Reference: {reference}\nWill you come?",
        AR: "تذكير: لدى {name} موعد.\n{doctor}، {branch}\n{time}\n"
        "رقم الحجز: {reference}\nهل ستحضر؟",
    },
    "visit_confirmed": {
        EN: "Thank you, your appointment is confirmed.\n{doctor}, {branch}\n{time}\n"
        "Please arrive 10 minutes early.",
        AR: "شكراً، تم تأكيد موعدك.\n{doctor}، {branch}\n{time}\nيرجى الوصول قبل الموعد بعشر دقائق.",
    },
    "already_confirmed": {
        EN: "This appointment is already confirmed. See you then!\n{doctor}, {branch}\n{time}",
        AR: "هذا الموعد مؤكد من قبل. نراك قريباً!\n{doctor}، {branch}\n{time}",
    },
    "reminder_over": {
        EN: "This appointment was cancelled or has already started, so I changed nothing.",
        AR: "هذا الموعد ملغى أو بدأ بالفعل، لذلك لم أغيّر شيئاً.",
    },
    "reminder_old_time": {
        EN: "That button belongs to an old time, so I changed nothing.",
        AR: "هذا الزر يخص وقتاً قديماً، لذلك لم أغيّر شيئاً.",
    },
    "visit_now": {
        EN: "Your appointment {reference} is now:\n{doctor}, {branch}\n{time}",
        AR: "موعدك {reference} الآن:\n{doctor}، {branch}\n{time}",
    },
    "unsupported": {
        EN: "I can only read text messages here, not voice, pictures or files. Please type your "
        "message. If this is an emergency, call an ambulance now: {numbers}.",
        AR: "أقدر أقرأ الرسائل المكتوبة فقط، وليس الصوت أو الصور أو الملفات. اكتب رسالتك من فضلك. "
        "إذا كانت الحالة طارئة فاتصل بالإسعاف الآن: {numbers}.",
    },
    "was_offline": {
        EN: "Sorry, we were offline when you wrote. Please send your message again. If this is an "
        "emergency, call an ambulance now: {numbers}.",
        AR: "عذراً، لم نكن متصلين عندما كتبت. أرسل رسالتك مرة أخرى من فضلك. إذا كانت الحالة طارئة "
        "فاتصل بالإسعاف الآن: {numbers}.",
    },
    "try_again": {
        EN: "Sorry, something went wrong on our side. Please send your last message again, or type "
        '"staff" to talk to our staff. If this is urgent, call an ambulance: {numbers}.',
        AR: 'عذراً، حدث خطأ من جهتنا. أرسل رسالتك الأخيرة مرة أخرى من فضلك، أو اكتب "موظف" للتحدث '
        "مع فريقنا. إذا كانت الحالة عاجلة فاتصل بالإسعاف: {numbers}.",
    },
    "arrived_late": {
        EN: "An earlier message from you arrived late, after a newer one, so I did not use it.",
        AR: "وصلت رسالة سابقة منك متأخرة، بعد رسالة أحدث، لذلك لم أستخدمها.",
    },
    # Booking errors, by the code of the BookingError
    "SLOT_TAKEN": {
        EN: "Sorry, someone else has just taken that time. Please choose another one.",
        AR: "عذراً، حجز شخص آخر هذا الوقت قبل لحظات. اختر وقتاً آخر.",
    },
    "SLOT_IN_PAST": {
        EN: "Sorry, that time has passed. Please choose another one.",
        AR: "عذراً، فات هذا الوقت. اختر وقتاً آخر.",
    },
    "SLOT_NOT_FOUND": {
        EN: "Sorry, that time is no longer available. Please choose another one.",
        AR: "عذراً، لم يعد هذا الوقت متاحاً. اختر وقتاً آخر.",
    },
}

# On a voice call: shorter, and without "type", "here" or buttons. Anything else is said as above.
VOICE_TEXTS = {
    "greeting": {
        EN: "Hello, this is the virtual receptionist of the CodeCelix demo clinic. I can book an "
        "appointment or answer a question. How can I help?",
        AR: "أهلاً وسهلاً، معك موظف الاستقبال الافتراضي في عيادة كودسيليكس التجريبية. أقدر أحجز لك "
        "موعداً أو أجاوب على سؤالك. كيف أقدر أساعدك؟",
    },
    "emergency": {
        EN: "This may be an emergency. Please call an ambulance now: {numbers}. I repeat: "
        "{numbers}. The number is also on your screen.",
        AR: "قد تكون هذه حالة طارئة. اتصل بالإسعاف الآن: {numbers}. أكرر: {numbers}. "
        "الرقم ظاهر أيضاً على الشاشة.",
    },
    "emergency_staff_alerted": {
        EN: "I have alerted our staff. Do not wait for them. I will end this call now, so that you "
        "can call the ambulance.",
        AR: "أبلغت فريقنا. لا تنتظر ردهم. سأنهي هذه المكالمة الآن حتى تتصل بالإسعاف.",
    },
    "llm_unavailable": {
        EN: "Sorry, I could not process that. You can say: book an appointment, or: talk to a "
        "person. If this is urgent, call an ambulance.",
        AR: "عذراً، لم أتمكن من معالجة ذلك. يمكنك أن تقول: حجز موعد، أو: التحدث مع موظف. "
        "إذا كانت الحالة عاجلة فاتصل بالإسعاف.",
    },
    "handoff_patient_request": {
        EN: "All right. I have sent this conversation to our staff. They cannot join this call, "
        "but they will answer in the chat on this page. Press: continue in the chat.",
        AR: "تمام. أرسلت هذه المحادثة إلى فريقنا. لا يمكنهم الانضمام إلى المكالمة، لكنهم "
        "سيردون عليك في المحادثة المكتوبة على هذه الصفحة. اضغط: المتابعة في المحادثة.",
    },
    "handoff_low_confidence": {
        EN: "I want to be sure you get the right help, so I have sent this conversation to our "
        "staff. They will answer in the chat on this page. Press: continue in the chat.",
        AR: "حتى تحصل على المساعدة الصحيحة، أرسلت هذه المحادثة إلى فريقنا. سيردون عليك في المحادثة "
        "المكتوبة على هذه الصفحة. اضغط: المتابعة في المحادثة.",
    },
    "handoff_change_booking": {
        EN: "Our staff will help you with your booking. They will answer in the chat on this page. "
        "Press: continue in the chat.",
        AR: "سيساعدك فريقنا في أمر الحجز، وسيردون عليك في المحادثة المكتوبة على هذه الصفحة. "
        "اضغط: المتابعة في المحادثة.",
    },
    "ask_symptom": {EN: "What is the problem?", AR: "ما المشكلة؟"},
    "ask_faq": {EN: "What would you like to know?", AR: "ماذا تريد أن تعرف؟"},
    "ask_duration": {
        EN: "I am sorry you are not feeling well. How long have you had this?",
        AR: "سلامتك. منذ متى وأنت تشعر بهذا؟",
    },
    "routing": {
        EN: "Our {specialty} department can see you. This is not a diagnosis.",
        AR: "يمكن لقسم {specialty} استقبالك. هذا ليس تشخيصاً.",
    },
    "ask_day": {EN: "Which day suits you?", AR: "أي يوم يناسبك؟"},
    "ask_time": {EN: "On {day} these times are free:", AR: "يوم {day} هذه الأوقات متاحة:"},
    "more_days": {EN: "Or name a later day.", AR: "أو اذكر يوماً آخر."},
    "more_times": {EN: "Or name another time.", AR: "أو اذكر وقتاً آخر."},
    "time_not_free": {EN: "That time is not free.", AR: "هذا الوقت غير متاح."},
    "held": {EN: "I am holding that time for you.", AR: "حجزت لك هذا الوقت مؤقتاً."},
    "ask_name": {
        EN: "What is the patient's first and last name? Please use a made-up name for this demo.",
        AR: "ما الاسم الأول واسم العائلة للمريض؟ استخدم اسماً وهمياً في هذه النسخة التجريبية.",
    },
    "invalid_name": {EN: "Sorry, I did not get the name.", AR: "عذراً، لم أسمع الاسم جيداً."},
    "ask_phone": {
        EN: "What is your mobile number? A made-up number, please. Say it digit by digit.",
        AR: "ما رقم الجوال؟ استخدم رقماً وهمياً من فضلك، وقل الأرقام واحداً واحداً.",
    },
    "invalid_phone": {
        EN: "That does not sound like a full mobile number. Let us start again.",
        AR: "يبدو أن رقم الجوال غير صحيح. لنبدأ من جديد.",
    },
    "phone_part": {EN: "I have {digits}. Please go on.", AR: "سجلت {digits}. أكمل من فضلك."},
    "at_reception": {EN: "to be shown at the reception", AR: "تُعرض عند الاستقبال"},
    "ask_confirm": {
        EN: "Let me read it back. The patient is {name}. The mobile number is {phone}. "
        "{doctor}, {branch}, {time}. Please bring your ID and insurance card to the reception. "
        "Shall I book it?",
        AR: "دعني أراجع البيانات. المريض {name}. رقم الجوال {phone}. "
        "الموعد عند {doctor}، {branch}، {time}. "
        "يرجى إحضار الهوية وبطاقة التأمين إلى الاستقبال. هل أؤكد الحجز؟",
    },
    "not_confirmed": {
        EN: "All right, nothing is booked yet. You can say: change my details, another time, or "
        "cancel.",
        AR: "تمام، لم أحجز شيئاً بعد. يمكنك أن تقول: تعديل بياناتي، أو وقت آخر، أو إلغاء.",
    },
    "booked": {
        EN: "Your appointment is booked. The reference is {reference}. It is also on your screen. "
        "Please arrive 10 minutes early. Is there anything else?",
        AR: "تم حجز موعدك. رقم الحجز {reference}، وهو ظاهر أيضاً على الشاشة. "
        "يرجى الوصول قبل الموعد بعشر دقائق. هل تحتاج أي شيء آخر؟",
    },
    "say_again": {
        EN: "Sorry, I did not understand that. Could you say it again in other words?",
        AR: "عذراً، لم أفهم ذلك. هل يمكنك أن تعيده بكلمات أخرى؟",
    },
    "anything_else": {EN: "Is there anything else?", AR: "هل تحتاج أي شيء آخر؟"},
    "goodbye": {EN: "Thank you for calling.", AR: "شكراً لاتصالك."},
    "one_moment": {EN: "One moment, please.", AR: "لحظة من فضلك."},
    "try_again": {
        EN: "Sorry, something went wrong on our side. Please say that again. If this is urgent, "
        "call an ambulance: {numbers}.",
        AR: "عذراً، حدث خطأ من جهتنا. أعد ما قلته من فضلك. إذا كانت الحالة عاجلة فاتصل "
        "بالإسعاف: {numbers}.",
    },
}

LABELS = {
    "action:book": {EN: "Book an appointment", AR: "حجز موعد"},
    "action:symptoms": {EN: "Describe symptoms", AR: "وصف الأعراض"},
    "action:faq": {EN: "Ask a question", AR: "لدي سؤال"},
    "action:back": {EN: "Back", AR: "رجوع"},
    "action:language": {EN: "Continue in English", AR: "المتابعة بالعربية"},
    "symptom:tooth": {EN: "Tooth or gum pain", AR: "ألم في الأسنان أو اللثة"},
    "symptom:skin": {EN: "Skin rash or acne", AR: "طفح جلدي أو حب شباب"},
    "symptom:cold": {EN: "Fever, cough or cold", AR: "حرارة أو سعال أو زكام"},
    "symptom:stomach": {EN: "Stomach ache", AR: "ألم في المعدة"},
    "symptom:other": {EN: "Something else, I will type it", AR: "شيء آخر، سأكتبه"},
    "action:staff": {EN: "Talk to staff", AR: "التحدث مع موظف"},
    "duration:today": {EN: "Since today", AR: "من اليوم"},
    "duration:days": {EN: "A few days", AR: "منذ أيام"},
    "duration:week": {EN: "A week or more", AR: "أسبوع أو أكثر"},
    "duration:month": {EN: "A month or more", AR: "شهر أو أكثر"},
    "age:adult": {EN: "An adult", AR: "شخص بالغ"},
    "age:child": {EN: "A child", AR: "طفل"},
    "page:next": {EN: "More times", AR: "أوقات أخرى"},
    "page:days": {EN: "Another day", AR: "يوم آخر"},
    "hold:renew": {EN: "Hold it again", AR: "احجز الوقت مؤقتاً مرة أخرى"},
    "hold:other": {EN: "Choose another time", AR: "اختيار وقت آخر"},
    "national_id:demo": {EN: "Use a demo ID", AR: "استخدام هوية تجريبية"},
    "insurance:none": {EN: "No insurance, I will pay", AR: "بدون تأمين، سأدفع بنفسي"},
    "policy:demo": {EN: "Use a demo policy", AR: "استخدام وثيقة تجريبية"},
    "confirm:yes": {EN: "Yes, book it", AR: "نعم، احجز"},
    "confirm:edit": {EN: "Change my details", AR: "تعديل بياناتي"},
    "confirm:cancel": {EN: "Cancel", AR: "إلغاء"},
    "action:my-bookings": {EN: "My appointments", AR: "مواعيدي"},
    "change:move": {EN: "Change the time", AR: "تغيير الوقت"},
    "change:cancel": {EN: "Cancel it", AR: "إلغاء الموعد"},
    "change:keep": {EN: "Keep it", AR: "إبقاء الموعد"},
    "change:yes_cancel": {EN: "Yes, cancel it", AR: "نعم، ألغِ الموعد"},
    "change:yes_move": {EN: "Yes, change it", AR: "نعم، غيّر الموعد"},
    "reminder:confirm": {EN: "Confirm", AR: "تأكيد"},
    "reminder:move": {EN: "Reschedule", AR: "تغيير الوقت"},
    "reminder:cancel": {EN: "Cancel", AR: "إلغاء"},
}

# Shorter names for WhatsApp, where a button has 20 characters and a list line has 24. The full
# name is always in the message itself.
SHORT_LABELS = {
    "symptom:other": {EN: "Something else", AR: "شيء آخر"},
    "hold:renew": {EN: "Hold it again", AR: "احجزه مرة أخرى"},
    "hold:other": {EN: "Another time", AR: "وقت آخر"},
    "insurance:none": {EN: "No insurance", AR: "بدون تأمين"},
    "policy:demo": {EN: "Use a demo policy", AR: "وثيقة تجريبية"},
    "symptom:tooth": {EN: "Tooth or gum pain", AR: "ألم أسنان أو لثة"},
    "symptom:skin": {EN: "Skin rash or acne", AR: "طفح أو حب شباب"},
    "symptom:cold": {EN: "Fever, cough or cold", AR: "حرارة أو زكام"},
    "faq:opening-hours": {EN: "Opening hours", AR: "ساعات العمل"},
    "faq:locations": {EN: "Locations", AR: "مواقع الفروع"},
    "faq:specialties": {EN: "Departments", AR: "الأقسام"},
    "faq:consultation-fee": {EN: "Consultation fee", AR: "رسوم الاستشارة"},
    "faq:insurance": {EN: "Insurance", AR: "التأمين"},
    "faq:payment-methods": {EN: "Payment methods", AR: "طرق الدفع"},
    "faq:what-to-bring": {EN: "What to bring", AR: "ماذا أحضر معي"},
    "faq:female-doctor": {EN: "Female doctors", AR: "الطبيبات"},
}
LIST_BUTTON = {EN: "Choose", AR: "اختر"}
CALENDAR_BUTTON = {EN: "Add to calendar", AR: "أضف إلى التقويم"}

# The national ID that each country uses, with its length as a hint.
ID_NAMES = {
    "AE": {EN: "Emirates ID number (15 digits)", AR: "رقم الهوية الإماراتية (15 رقماً)"},
    "SA": {
        EN: "national ID or Iqama number (10 digits)",
        AR: "رقم الهوية الوطنية أو الإقامة (10 أرقام)",
    },
    "QA": {EN: "Qatar ID number (11 digits)", AR: "رقم البطاقة الشخصية القطرية (11 رقماً)"},
}

# Shown beside an appointment, by the timezone of the branch.
TIMEZONES = {
    "Asia/Dubai": {EN: "Dubai time", AR: "بتوقيت دبي"},
    "Asia/Riyadh": {EN: "Riyadh time", AR: "بتوقيت الرياض"},
    "Asia/Qatar": {EN: "Doha time", AR: "بتوقيت الدوحة"},
}

# Monday first, like date.weekday(). Written out because Python's names depend on the system.
WEEKDAYS = {
    EN: "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split(),
    AR: "الاثنين الثلاثاء الأربعاء الخميس الجمعة السبت الأحد".split(),
}
MONTHS = {
    EN: "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(),
    AR: "يناير فبراير مارس أبريل مايو يونيو يوليو أغسطس سبتمبر أكتوبر نوفمبر ديسمبر".split(),
}


def say(key: str, language: Language, **values: str) -> str:
    return TEXTS[key][language].format(**values)


def voice_text(key: str, language: Language, **values: str) -> str:
    """Like say(), but for a voice call."""
    texts = VOICE_TEXTS if key in VOICE_TEXTS else TEXTS
    return texts[key][language].format(**values)


def text_for(channel: Channel, key: str, language: Language, **values: str) -> str:
    return (voice_text if channel == Channel.VOICE else say)(key, language, **values)


def label(value: str, language: Language) -> str:
    return LABELS[value][language]


def name_of(item, language: Language, field: str = "name") -> str:
    """Pick the Arabic or English name of a branch, specialty or slot."""
    return getattr(item, f"{field}_{language.value}")


def day_label(day: date, language: Language) -> str:
    return f"{WEEKDAYS[language][day.weekday()]} {day.day} {MONTHS[language][day.month - 1]}"


def time_label(moment: datetime, language: Language) -> str:
    morning, afternoon = ("AM", "PM") if language == EN else ("صباحاً", "مساءً")
    return f"{moment.hour % 12 or 12}:{moment:%M} {morning if moment.hour < 12 else afternoon}"


def appointment_label(moment: datetime, timezone: str, language: Language) -> str:
    """For example "Sunday 27 Dec, 12:30 PM (Dubai time)". `moment` is in the clinic's time."""
    comma = "," if language == EN else "،"
    day, time = day_label(moment.date(), language), time_label(moment, language)
    return f"{day}{comma} {time} ({TIMEZONES[timezone][language]})"


def ambulance_numbers(country: str | None, language: Language) -> str:
    """The number of the patient's country, or all three when the country is unknown."""
    if country in AMBULANCE:
        return AMBULANCE[country][language]
    separator = ", " if language == EN else "، "
    return separator.join(numbers[language] for numbers in AMBULANCE.values())


def emergency_reply(
    category: str,
    country: str | None,
    language: Language,
    alerted: bool,
    channel: Channel = Channel.WEB,
) -> str:
    numbers = ambulance_numbers(country, language)
    parts = [text_for(channel, "emergency", language, numbers=numbers)]
    if category == "self_harm":
        parts.append(say("emergency_self_harm", language))
    if alerted:  # never claim it when saving the alert failed
        parts.append(text_for(channel, "emergency_staff_alerted", language))
    return "\n".join(parts)
