"""Real Telugu course material and a separate, map-only sample aggregate."""
import json
from pathlib import Path

from services.demand_places import ZONES
from services.skill_demand import level

QUIZ_TEXT = json.loads(Path(__file__).with_name("quiz_text.json").read_text(encoding="utf-8"))

# Title, YouTube ID, verified duration, Telugu overview, objectives, five questions.
# Each row lists the correct option first. Rotate positions on import.
PLUMBING = [
    ("Advanced Pipe Fitting", "zvaicTCD-AE", 888,
     "సీపీవీసీ పైపుల కొలతలు, మలుపులు, జాయింట్ల అమరికను ప్రత్యక్షంగా చూడండి.",
     ["Plan a CPVC route", "Distinguish tees, elbows and couplers", "Inspect a finished joint"], """
Which fitting changes direction by a right angle?|90° elbow|Tee|Straight coupling|End cap
What creates a branch in a straight run?|Tee|Plug|Elbow|Washer
What should be checked before cutting?|Length including socket depth|Paint colour|Water bill|Valve brand
Which connection joins two straight lengths of the same size?|Coupler|End cap|Tank float|Tap handle
Where do you find the required joint curing time?|Cement manufacturer's instructions|Pipe colour|Meter dial|Room size"""),
    ("Detecting and Repairing Water Leaks", "E51uDGfmoM8", 237,
     "కుళాయి నుంచి నీరు కారే కారణాన్ని గుర్తించి వాషర్ మార్పు, మరమ్మత్తు తర్వాత తనిఖీ తెలుసుకోండి.",
     ["Trace the drip", "Identify a worn washer", "Check the repaired tap"], """
Which symptom suggests a worn tap seal?|Dripping when closed|Dry spout|Loose wall tile|Low light
What comes before opening the tap body?|Isolate water and relieve pressure|Raise water pressure|Remove the meter|Paint the handle
What should match the original washer?|Size and seating profile|Packaging colour|Price|Tool length
Why dry the surface before checking?|Spot fresh moisture|Increase flow|Soften metal|Change pipe size
What confirms a successful repair?|No drips after cycling the tap|A new handle|A brighter finish|A larger basin"""),
    ("Bathroom Plumbing Installation", "daUVpeKtYrU", 620,
     "బాత్రూమ్ వాల్ మిక్సర్ భాగాలు, ఇన్లెట్ కొలతలు, అమరిక మరియు లీకేజీ తనిఖీ నేర్చుకోండి.",
     ["Identify mixer inlets", "Check wall alignment", "Test flow and seals"], """
What does a wall mixer combine?|Hot and cold supplies|Air and power|Two drains|Waste and fresh water
What measurement matters for mixer fit?|Inlet centre spacing|Ceiling height|Window width|Tile thickness alone
What helps check horizontal alignment?|Spirit level|Washer|Drain trap|Sponge
What prevents scratching a plated finish?|Protected tool jaws|Bare serrated jaws|A steel file|Sandpaper
What should be inspected with water restored?|Both inlet joints for leaks|Only the packaging|Only the mirror|Only the floor colour"""),
    ("Tap and Valve Installation", "aTmzpxhFv4w", 358,
     "నీటి కుళాయి అమర్చే ముందు వాల్వ్, థ్రెడ్ పరిమాణం మరియు సీల్‌ను పరిశీలించండి.",
     ["Locate the shutoff", "Match tap threads", "Verify free movement"], """
What controls water to the fixture?|Isolation valve|Drain grate|Handle cover|Overflow pipe
What must match the outlet?|Thread size and type|Basin colour|Mirror width|Floor height
What may indicate cross-threading?|Resistance at the first turn|Smooth engagement|A dry floor|A closed supply
Why avoid excessive tightening?|It can damage the fitting|It improves the finish|It cleans the valve|It lowers the bill
How should the installed tap operate?|Smoothly without leaks|Only with pliers|With a persistent drip|With a loose base"""),
    ("Water Tank Maintenance", "l4BFxS_Vl48", 719,
     "నీటి ట్యాంక్ పైపులు, ఇన్లెట్ మరియు అవుట్‌లెట్ కనెక్షన్లను గుర్తించి లీకేజీ కోసం తనిఖీ చేయండి.",
     ["Trace tank connections", "Recognise overflow symptoms", "Plan a maintenance check"], """
Which connection fills a storage tank?|Inlet|Drain|Overflow|Inspection cover
Which line supplies fixtures from the tank?|Outlet|Overflow|Vent|Service hatch
What can a constant overflow suggest?|A faulty fill control|A sealed drain|A sound lid|A new outlet
Where should you inspect for seepage?|Around tank fittings|Only at the tap handle|Only at the meter display|Only on the lid
What belongs in the maintenance record?|Inspection date and observed leaks|Only tank colour|Only pipe brand|Only tool cost"""),
]

ELECTRICAL = [
    ("Basic Electrical Wiring", "X1XnopPb-Ns", 548,
     "ఇంటి వైరింగ్‌లో ఫేజ్, న్యూట్రల్ మరియు రక్షణ ఎర్త్ పాత్రలు తెలుసుకోండి. శిక్షణ పొందిన నిపుణుల పర్యవేక్షణ తప్పనిసరి.",
     ["Recognise conductor functions", "Read circuit labels", "Explain safe isolation"], """
What describes a phase conductor?|It can carry hazardous voltage|It is always safe|It is a mounting clip|It is a fuse label
What is the usual neutral function?|Normal return path|Mechanical support|Cable insulation|Protective cover
What is protective earth intended for?|Fault protection|Everyday switching|Speed control|Lighting adjustment
What identifies a circuit most reliably?|Verified circuit tracing|Cable colour alone|Wall colour|Room size
Who verifies absence of voltage before work?|A qualified person with suitable test equipment|A bystander|The homeowner by touch|Anyone using a light switch"""),
    ("Switchboard Installation", "c-U6Zq3YH-A", 266,
     "స్విచ్‌బోర్డ్ భాగాలు, టెర్మినల్ గుర్తులు మరియు అమరిక తనిఖీలను గమనించండి.",
     ["Identify board components", "Read device ratings", "Recognise unsafe terminations"], """
What must happen before opening a board?|Qualified isolation and verification|Switch off a lamp only|Touch the terminals|Remove labels
What identifies a terminal's intended function?|Device markings and diagram|Cover colour|Position alone|Screw colour
What should match the intended load?|Device rating|Faceplate pattern|Wall paint|Room name
What may result from a loose termination?|Overheating|Lower resistance guaranteed|Better insulation|More protection
Why fit a proper enclosure?|Prevent contact with hazardous parts|Raise voltage|Replace a breaker|Increase current"""),
    ("Electrical Fault Detection", "K6vb9yLq5Oo", 872,
     "మోటారు వైండింగ్ లోపాల లక్షణాలు, పరీక్షా పరికరాలు మరియు ఫలితాల నమోదు గురించి తెలుసుకోండి.",
     ["Classify winding faults", "Recognise meter functions", "Record diagnostic evidence"], """
What is an open circuit?|A broken current path|A sealed enclosure|A working fuse|A normal load
Which fault creates an unintended low resistance path?|Short circuit|Open switch|Disconnected load|Intact insulation
What is required before resistance testing?|Verified isolation and safe discharge|Energised leads|A rotating motor|A wet workbench
What should readings be compared with?|Manufacturer specifications|Cable price|Paint colour|Room height
What should a fault report include?|Symptoms and measured values|Only a guess|Only the tool colour|Only the visit time"""),
    ("Fan Installation and Repair", "picn9h27oP4", 329,
     "సీలింగ్ ఫ్యాన్ భాగాలు, మౌంటింగ్ మరియు అసాధారణ శబ్దం లేదా కంపనానికి కారణాలు గుర్తించండి.",
     ["Identify the mounting assembly", "Recognise blade imbalance", "Plan inspection checks"], """
What should support the fan?|A fan-rated mounting point|A cable alone|A decorative panel|A light shade
What can uneven blades cause?|Wobble|Better insulation|Higher supply voltage|Lower ceiling height
What comes before mechanical inspection?|Verify isolation and wait for blades to stop|Run at full speed|Hold moving blades|Remove the guard while running
Where are compatible spare parts specified?|Model service manual|Paint chart|Room plan|Power bill
What requires stopping a fan for inspection?|Severe vibration|Normal quiet running|A clean finish|A new label"""),
    ("Electrical Safety Practices", "BoJebw35FLc", 643,
     "ఆర్‌సీసీబీ పాత్ర, విద్యుత్ ప్రమాదాల నివారణ మరియు సురక్షిత ఐసోలేషన్ గురించి తెలుసుకోండి. లైవ్ పరీక్షలు అనుకరించవద్దు.",
     ["Explain residual current protection", "Recognise limits of protective devices", "Identify safe escalation steps"], """
What does an RCCB detect?|An imbalance in outgoing and returning current|Room temperature|Fan speed|Monthly energy use
What does an RCCB alone not provide?|Full overload protection|Residual current detection|A trip function|A test facility
What prevents accidental re-energisation during maintenance?|Approved isolation and lockout procedures|A verbal reminder alone|A dim lamp|An open door
What should happen after repeated unexplained trips?|Keep isolated for qualified investigation|Bypass protection|Repeatedly reset|Increase the rating blindly
Does viewing a live demonstration qualify someone to perform it?|No, qualified supervision and training are required|Yes after one video|Yes with a phone|Yes after a quiz"""),
]


PAINTING = [
    ("Choosing Rollers and Brushes", "6-NEcPEdMH8", 403,
     "ఇంటి పెయింటింగ్ కోసం సరైన రోలర్, బ్రష్ మరియు అవసరమైన పరికరాలను ఎంచుకోవడం నేర్చుకోండి.",
     ["Compare brush and roller uses", "Choose tools for a surface"], """
Which tool covers a large flat wall evenly?|Roller|Chisel|Spanner|Measuring tape
Which tool suits detailed edges?|Angled brush|Wide roller|Drill|Hammer
What guides roller selection?|Surface texture|Door height|Wall colour alone|Bucket size
What helps protect window trim?|Masking tape|Primer alone|Sandpaper|Extra paint
What helps distribute paint across a roller?|Ridged paint tray|Nail puller|Pipe wrench|Wire cutter""")
]
CARPENTRY = [
    ("Wooden Door Fitting", "-Guh6PCUJq4", 963,
     "చెక్క తలుపు కొలతలు, కీలు అమరిక, తలుపు సరిగ్గా తెరుచుకోవడం ఎలా తనిఖీ చేయాలో గమనించండి.",
     ["Identify door hardware", "Check alignment and clearance"], """
What lets a door swing?|Hinge|Latch plate|Trim|Door stop
Which tool checks a vertical frame?|Spirit level|Sandpaper|Plane|Mallet
What should be measured before fitting?|Frame opening|Room colour|Handle finish|Floor price
What does a pilot hole help prevent?|Wood splitting|Paint fading|Metal corrosion|Door staining
How do you check final clearance?|Swing the door through its range|Check colour|Remove hinges|Tighten the latch alone""")
]
MECHANICS = [
    ("Motorcycle Engine Oil Service", "J7Ggs2Bqu4Q", 928,
     "బైక్ ఇంజిన్ ఆయిల్ రకం, పాత ఆయిల్ సేకరణ, ఆయిల్ స్థాయి తనిఖీ గురించి తెలుసుకోండి.",
     ["Identify oil service tools", "Read the manufacturer service requirements"], """
Where do you find the required oil grade?|Owner's manual|Tyre label|Horn cover|Seat height
What collects used engine oil?|Drain pan|Air filter|Fuel tank|Toolbox
What determines refill quantity?|Model specification|Bottle size|Tyre diameter|Bike colour
What should be checked around the drain plug after service?|Oil leaks|Chain colour|Seat lock|Battery size
What belongs in the service log?|Date and odometer reading|Helmet colour|Trip destination|Parking fee""")
]

CATALOG = {"Electrician": ELECTRICAL, "Plumber": PLUMBING, "Painter": PAINTING,
           "Carpenter": CARPENTRY, "Mechanic": MECHANICS}


def courses(trade):
    for i, (title, video, duration, description, objectives, quiz) in enumerate(CATALOG[trade]):
        questions = []
        for j, line in enumerate(quiz.strip().splitlines()):
            prompt, *options = line.split("|")
            correct = (i + j * 3) % 4
            options.insert(correct, options.pop(0))
            text = QUIZ_TEXT[video][j]
            translations = {"explanation": text["explanation"]}
            for lang in ("te", "hi"):
                # Move the same choice in all three versions. Never store a second answer key.
                translated = list(text[lang]["options"])
                translated.insert(correct, translated.pop(0))
                translations[lang] = {**text[lang], "options": translated}
            questions.append(dict(prompt=prompt, options=options, correct=correct, translations=translations))
        yield dict(domain=trade, level="Intermediate" if i == 2 or title.startswith("Advanced") else "Beginner", skill=title, title=title, description=description,
                   video_url=f"https://www.youtube.com/watch?v={video}",
                   thumbnail=f"https://i.ytimg.com/vi/{video}/hqdefault.jpg",
                   duration=duration, objectives=objectives, questions=questions, published=True)


def sample_demand(days, city):
    """Only the explicit sample map uses these fictional counts at public landmarks."""
    profiles = [(18, 8, 4, 29), (9, 22, 7, 18), (27, 4, 12, 6), (6, 15, 24, 9), (13, 5, 9, 19)]
    areas = []
    for index, (trade, lessons) in enumerate(CATALOG.items()):
        for j, (area, center) in enumerate(ZONES[city].items()):
            for k, lesson in enumerate(lessons[:2]):
                total = profiles[index][(j + k + list(ZONES).index(city)) % 4]
                count = {7: max(1, total // 4), 30: total * 2 // 3, 90: total}[days]
                areas.append(dict(area=area, center=center, count=count, bookings=count * 2 // 3,
                                  level=level(count), profession=trade, nearby=False, gap=False,
                                  skill=lesson[0], lesson_ids=[]))
    return dict(location=city, areas=areas)
