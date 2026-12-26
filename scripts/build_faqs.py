"""Build/refresh data/faqs.csv with frequently asked questions.

Rows: question, answer, source, status, timestamp
status: 'curated' for hand-verified answers, 'auto'/'manual' appended at runtime.
"""
import csv
import datetime
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.core.config import get_settings

FAQS = [
    # --- About ---
    ("What is Alkhidmat Foundation?",
     "Alkhidmat Foundation is Pakistan's leading humanitarian and disaster relief organization. It provides free medical camps, mobile health units, food, clean water, shelter, and rehabilitation services across Pakistan and internationally.",
     "about-alkhidmat.md", "curated"),
    ("What does Alkhidmat do?",
     "Alkhidmat provides disaster relief and long-term development including free medical camps, mobile medical units, food distribution, clean drinking water, shelter, and rehabilitation for vulnerable communities.",
     "about-alkhidmat.md", "curated"),
    ("Is Alkhidmat a government organization?",
     "No. Alkhidmat Foundation is a private nonprofit humanitarian organization founded in Pakistan, working independently with donor support.",
     "about-alkhidmat.md", "curated"),
    ("Where is Alkhidmat headquartered?",
     "Alkhidmat's head office is in Garden City, Rawalpindi, Pakistan. It operates centers and programs across Pakistan and in other countries.",
     "contact.md", "curated"),
    # --- Health services ---
    ("What health services does Alkhidmat provide?",
     "Alkhidmat runs general medical camps, Mobile Medical Units (MMUs), dental camps, maternal & child health services, eye camps, free medicine distribution, and disaster medical relief — all free of cost.",
     "health-programs.md", "curated"),
    ("Are Alkhidmat medical services free?",
     "Yes. All Alkhidmat medical camps and mobile health units provide free healthcare services to the public, especially the underprivileged.",
     "health-programs.md", "curated"),
    ("What is a Mobile Medical Unit (MMU)?",
     "An MMU is a fully equipped mobile clinic that travels to underserved areas bringing doctors, staff, medicines, and basic diagnostics directly to communities that lack access to healthcare.",
     "health-programs.md", "curated"),
    ("Does Alkhidmat provide maternal and child health services?",
     "Yes. Alkhidmat conducts maternal health camps, child vaccination drives, nutrition programs, and awareness sessions for mothers and children.",
     "health-programs.md", "curated"),
    ("Does Alkhidmat have dental and eye camps?",
     "Yes. Alkhidmat regularly organizes free dental camps and eye camps (including cataract screening and treatment referrals) across Pakistan.",
     "health-programs.md", "curated"),
    ("Does Alkhidmat give free medicines?",
     "Yes, Alkhidmat distributes free essential medicines at its medical camps and through its health programs.",
     "health-programs.md", "curated"),
    # --- Getting treatment / camps ---
    ("How can I get free medical treatment from Alkhidmat?",
     "Visit your nearest Alkhidmat medical camp or Mobile Medical Unit, or contact the nearest Alkhidmat center to ask about upcoming health camps in your area.",
     "health-programs.md", "curated"),
    ("How do I find a medical camp near me?",
     "Use the 'nearest center' option in this chat or check the centers list — Alkhidmat announces camp schedules through its website and local centers.",
     "contact.md", "curated"),
    ("Do I need an appointment or registration for a medical camp?",
     "No prior appointment is needed for most Alkhidmat medical camps — patients are seen on a first-come basis. Some specialized camps may require registration at the venue.",
     "health-programs.md", "curated"),
    ("What should I bring to an Alkhidmat medical camp?",
     "Bring your CNIC/B-Form if available, any previous prescriptions or reports, and a list of medicines you currently take.",
     "health-programs.md", "curated"),
    # --- Emergency / disaster ---
    ("What is Alkhidmat's emergency helpline?",
     "For emergencies contact the Alkhidmat head office or your nearest center. Pakistan's national emergency number is 1122.",
     "contact.md", "curated"),
    ("Does Alkhidmat respond to disasters and emergencies?",
     "Yes. Alkhidmat is one of Pakistan's primary disaster response organizations, providing emergency medical teams, ambulances, food, and shelter during floods, earthquakes, and other crises.",
     "about-alkhidmat.md", "curated"),
    ("Does Alkhidmat provide ambulances?",
     "Yes, Alkhidmat operates ambulance services for patient transport and disaster response.",
     "health-programs.md", "curated"),
    # --- Donations ---
    ("How can I donate to Alkhidmat?",
     "You can donate online through the official Alkhidmat website, via bank transfer, or by visiting any Alkhidmat center. Receipts are issued for contributions.",
     "donations.md", "curated"),
    ("Is my donation to Alkhidmat tax-deductible?",
     "Alkhidmat issues donation receipts; tax deductibility depends on applicable local tax laws — please check with your accountant or the center for a tax-exempt certificate.",
     "donations.md", "curated"),
    ("Can I donate medicines or medical equipment?",
     "Yes — Alkhidmat accepts donations of medicines and medical supplies. Contact your nearest center or the head office for drop-off details and required item lists.",
     "donations.md", "curated"),
    ("Can I donate specifically for health programs?",
     "Yes, you can specify that your donation be used for Alkhidmat's health programs when donating online or at a center.",
     "donations.md", "curated"),
    # --- Volunteering ---
    ("How can I volunteer with Alkhidmat?",
     "Contact your nearest Alkhidmat center or the head office to register as a volunteer. Volunteers support medical camps, food distribution, and disaster relief.",
     "contact.md", "curated"),
    ("Can doctors volunteer at Alkhidmat camps?",
     "Yes — Alkhidmat welcomes volunteer doctors, nurses, and paramedics for its medical camps. Contact the health program team or nearest center to coordinate.",
     "health-programs.md", "curated"),
    # --- Locations / contact ---
    ("Where are Alkhidmat centers located?",
     "Alkhidmat operates centers across Pakistan including Rawalpindi (head office), Karachi, Lahore, Peshawar, and many other cities. Check the centers list or ask for the nearest one.",
     "contact.md", "curated"),
    ("What are Alkhidmat's working hours?",
     "Most Alkhidmat centers operate Monday–Sunday, roughly 9:00 AM to 6:00 PM. Head office hours are 9:00 AM–6:00 PM.",
     "contact.md", "curated"),
    ("How do I contact Alkhidmat head office?",
     "Visit the head office at Garden City, Rawalpindi, or use the contact details on the official website (alkhidmat.org / ahf.com.pk).",
     "contact.md", "curated"),
    ("Does Alkhidmat work internationally?",
     "Yes, Alkhidmat has conducted relief and development programs in multiple countries including Syria, Yemen, Afghanistan, and Somalia.",
     "about-alkhidmat.md", "curated"),
    # --- Urdu / Roman Urdu phrasing coverage ---
    ("Kya Alkhidmat ke medical services free hain?",
     "Ji haan, Alkhidmat ke saare medical camps aur mobile health units bilkul free hain — ilaaj, dawaiyan aur checkup sab free of cost.",
     "health-programs.md", "curated"),
    ("Medical camp kahan hai?",
     "Apne sheher ke qareeb medical camp jane ke liye 'nearest center' ka option use karein ya Alkhidmat center se camp schedule poochein.",
     "contact.md", "curated"),
    ("Alkhidmat mein donation kaise karein?",
     "Alkhidmat website par online donation, bank transfer, ya kisi bhi Alkhidmat center par raqam de kar donate kar saktay hain. Receipt milti hai.",
     "donations.md", "curated"),
    ("Alkhidmat volunteer kaise banein?",
     "Qareebi Alkhidmat center ya head office se rabta karein aur volunteer registration karwayein.",
     "contact.md", "curated"),
    ("Kya yahan medical diagnosis mil sakti hai?",
     "Ye assistant sirf Alkhidmat ki services ke baare mein maloomat deta hai. Medical diagnosis ke liye qualified doctor se mashwara lein — Alkhidmat ke medical camps par free checkup available hai.",
     "health-programs.md", "curated"),
    # --- More student/public FAQs ---
    ("When is the next Alkhidmat medical camp in my city?",
     "Camp schedules vary by city and are announced through Alkhidmat's website and local centers. Contact your nearest center for the upcoming schedule in your area.",
     "health-programs.md", "curated"),
    ("Does Alkhidmat provide free checkups?",
     "Yes — general health checkups, blood pressure, diabetes screening and basic diagnostics are provided free at Alkhidmat medical camps and Mobile Medical Units.",
     "health-programs.md", "curated"),
    ("Can I get free medicines for my family?",
     "Yes, essential medicines are distributed free at Alkhidmat medical camps. Visit a camp or contact your nearest center for details.",
     "health-programs.md", "curated"),
    ("What is Alkhidmat's blood bank service?",
     "Alkhidmat operates blood banks across Pakistan providing safe, screened blood for transfusions — supporting trauma victims, surgical patients, thalassemia and cancer patients.",
     "page-services-blood-bank.md", "curated"),
    ("Does Alkhidmat have an ambulance service?",
     "Yes, Alkhidmat operates ambulance services for patient transport and emergency/disaster response. Contact your nearest center for ambulance requests.",
     "page-services-ambulance.md", "curated"),
    ("What is a field hospital?",
     "A field hospital is a rapidly deployable medical facility Alkhidmat sets up in disaster-hit or underserved areas, offering emergency and inpatient care when regular hospitals are unavailable.",
     "page-services-field-hospital.md", "curated"),
    ("Does Alkhidmat help during floods?",
     "Yes — flood response is one of Alkhidmat's core disaster programs: rescue boats, food packs, clean water, medical camps and shelter for affected communities.",
     "about-alkhidmat.md", "curated"),
    ("Does Alkhidmat provide clean drinking water?",
     "Yes, Alkhidmat runs clean water projects including filtration plants and water supply in underserved and disaster-affected areas.",
     "about-alkhidmat.md", "curated"),
    ("How can I get my donation receipt?",
     "A receipt is issued for every donation — collect it at the center where you donated or download it from your account on the Alkhidmat website for online donations.",
     "donations.md", "curated"),
    ("Can I donate online internationally?",
     "Yes, Alkhidmat accepts online donations through its official website from anywhere in the world.",
     "donations.md", "curated"),
    ("Is there a Zakat donation option?",
     "Yes — Alkhidmat accepts Zakat and Sadaqah donations through its official donation channels.",
     "page-donations-islamic-giving-zakat.md", "curated"),
    ("How do I become a doctor volunteer at a camp?",
     "Contact the Alkhidmat health program team or your nearest center with your medical credentials (PMDC registration, specialization) to register as a camp volunteer.",
     "health-programs.md", "curated"),
    ("Can students volunteer for a few hours?",
     "Yes — short-term volunteering at camps and donation drives is welcome. Contact your nearest center to join the next camp or drive in your area.",
     "contact.md", "curated"),
    ("Does Alkhidmat provide job opportunities?",
     "Alkhidmat occasionally recruits staff and consultants through its official website careers page and center announcements. Volunteers and donors can also support via the portal.",
     "contact.md", "curated"),
    ("What is the difference between a medical camp and an MMU?",
     "A medical camp is a temporary setup at a fixed venue for a few days; an MMU (Mobile Medical Unit) is a fully equipped clinic that travels between areas bringing care directly to communities.",
     "health-programs.md", "curated"),
    ("Are Alkhidmat services available in villages too?",
     "Yes — Mobile Medical Units and outreach camps specifically target rural and remote communities that lack healthcare access.",
     "health-programs.md", "curated"),
    ("How do I know if a medical camp is genuine?",
     "All genuine Alkhidmat camps are announced on alkhidmat.org / ahf.com.pk and through official center channels. Be cautious of impostor camps and verify via your nearest center.",
     "contact.md", "curated"),
    ("Does Alkhidmat help sick people who can't afford treatment?",
     "Yes — Alkhidmat's health programs provide free consultations, medicines and referrals for patients who cannot afford private treatment.",
     "health-programs.md", "curated"),
    ("Can I request Alkhidmat to start a camp in my area?",
     "You can submit a request through the contact page on the Alkhidmat website or visit your nearest center — requests are reviewed based on community need.",
     "contact.md", "curated"),
    ("What are Alkhidmat's international programs?",
     "Alkhidmat has run relief and development programs in countries including Syria, Yemen, Afghanistan and Somalia — providing medical aid, food and shelter.",
     "page-about-us-where-we-work-international-partners.md", "curated"),
    ("Where can I see photos and videos of Alkhidmat's work?",
     "Ask me to 'show images/videos' and I'll display relevant media cards, or visit the official Alkhidmat website and social media pages.",
     "page-home.md", "curated"),
    # Roman Urdu additions
    ("Medical camp ka schedule kaise pata chalega?",
     "Camp schedule aapke sheher ke qareebi Alkhidmat center se poochein ya official website check karein — schedules city ke hisaab se announce hoti hain.",
     "health-programs.md", "curated"),
    ("Kya Alkhidmat free blood bank services deta hai?",
     "Ji haan, Alkhidmat ke blood banks screened blood transfusion ke liye provide karte hain — trauma victims, surgical patients aur patients in need ke liye.",
     "page-services-blood-bank.md", "curated"),
    ("Flood mein Alkhidmat kya madad karti hai?",
     "Flood response Alkhidmat ka core program hai — rescue, food packs, clean water, medical camps aur shelter affected communities ke liye.",
     "about-alkhidmat.md", "curated"),
    ("Kya online donation international ho sakti hai?",
     "Ji haan, Alkhidmat ki official website par duniya ke kisi bhi cheez se online donation ki ja sakti hai.",
     "donations.md", "curated"),
]


def build():
    settings = get_settings()
    path = Path(settings.faq_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    ts = datetime.datetime.utcnow().isoformat()

    # preserve runtime-appended rows (auto/manual) not in the curated set
    curated_qs = {q.strip().lower() for q, *_ in FAQS}
    extra_rows = []
    if path.exists():
        with path.open(newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r.get("question", "").strip().lower() not in curated_qs:
                    extra_rows.append([r.get("question", ""), r.get("answer", ""),
                                       r.get("source", ""), r.get("status", "auto"),
                                       r.get("timestamp", ts)])

    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["question", "answer", "source", "status", "timestamp"])
        for q, a, s, st in FAQS:
            w.writerow([q, a, s, st, ts])
        for row in extra_rows:
            w.writerow(row)
    print(f"[faqs] wrote {len(FAQS)} curated + {len(extra_rows)} preserved FAQs to {path}")


if __name__ == "__main__":
    build()
