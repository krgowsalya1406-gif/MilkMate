"""English / Tamil UI strings. Tamil is machine-assisted and NOT reviewed by a native speaker."""
from flask import request

T = {
    "Dashboard": "முகப்பு", "Farmers": "விவசாயிகள்", "Customers": "வாடிக்கையாளர்கள்",
    "Cattle": "கால்நடைகள்", "Health": "ஆரோக்கியம்", "Feed": "தீவனம்", "Milk collection": "பால் சேகரிப்பு",
    "Billing": "பில்லிங்", "Expenses": "செலவுகள்", "Marketplace": "சந்தை", "Reports": "அறிக்கைகள்",
    "Notifications": "அறிவிப்புகள்", "Log out": "வெளியேறு", "Log in": "உள்நுழை", "Register": "பதிவு செய்",
    "Email": "மின்னஞ்சல்", "Password": "கடவுச்சொல்", "Search": "தேடு", "Save": "சேமி", "Cancel": "ரத்து",
    "Add": "சேர்", "Edit": "திருத்து", "Delete": "நீக்கு", "Yes": "ஆம்", "No": "இல்லை",
    "Total milk today": "இன்றைய மொத்த பால்", "Morning": "காலை", "Evening": "மாலை",
    "Active farmers": "செயலில் உள்ள விவசாயிகள்", "Total cattle": "மொத்த கால்நடைகள்",
    "Pending payments": "நிலுவைத் தொகை", "Monthly profit (estimate)": "மாத லாபம் (மதிப்பீடு)",
    "Staff & users": "பணியாளர்கள்", "Suppliers": "விநியோகஸ்தர்கள்", "Employees": "ஊழியர்கள்",
    "Cold storage": "குளிர் சேமிப்பு", "Manufacturing": "தயாரிப்பு", "Schemes": "அரசு திட்டங்கள்",
    "AI assistant": "AI உதவியாளர்", "Language": "மொழி", "Dark mode": "இருள் பயன்முறை",
    "Forgot password?": "கடவுச்சொல் மறந்துவிட்டதா?", "Name": "பெயர்", "Phone": "தொலைபேசி",
    "Delivery": "விநியோகம்", "Subscriptions": "சந்தாக்கள்", "Transport": "போக்குவரத்து",
    "Welcome": "வணக்கம்", "Low stock": "குறைந்த இருப்பு", "Production": "உற்பத்தி",
}


def get_lang():
    lang = request.cookies.get("mm_lang", "en")
    return lang if lang in ("en", "ta") else "en"


def t(s):
    return T.get(s, s) if get_lang() == "ta" else s
