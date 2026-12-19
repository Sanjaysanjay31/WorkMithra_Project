"""Public reference points, not municipal boundaries or customer coordinates.

City centres: latlong.net places 8795 and 1207, GeoNames 1253102, 1253184,
1270668. Zone references are the coordinates of the named places on en.wikipedia.org.
"""
from math import cos, radians

CENTRES = {
    "Kakinada": (16.989065, 82.247467),
    "Rajahmundry": (17.004393, 81.783325),
    "Visakhapatnam": (17.68009, 83.20161),
    "Vijayawada": (16.50745, 80.64660),
    "Guntur": (16.29974, 80.45729),
}
ZONES = {
    "Kakinada": {"Sarpavaram": (17.010171, 82.225006), "JNTU Kakinada": (16.9786, 82.2406),
                 "Kakinada Town Station": (16.9672919, 82.2329441), "Kakinada Port Station": (16.9558, 82.2405)},
    "Rajahmundry": {"Godavari Station": (17.0072, 81.7713), "Rajahmundry Station": (16.984516, 81.784343),
                    "Dowleswaram": (16.955567, 81.793124)},
    "Visakhapatnam": {"Gajuwaka": (17.7, 83.2167), "Visakhapatnam Station": (17.7221, 83.2897),
                      "MVP Colony": (17.741413, 83.338700), "Madhurawada": (17.80167, 83.35333)},
    "Vijayawada": {"Vijayawada Junction": (16.5184, 80.6195), "Benz Circle": (16.49444, 80.66306)},
    "Guntur": {"Guntur Junction": (16.3008, 80.4428), "Gorantla": (16.3459, 80.4420),
               "Nallapadu": (16.2991, 80.3867)},
}
NAMES = {name.casefold(): name for name in CENTRES}
NAMES.update(rajamahendravaram="Rajahmundry", vizag="Visakhapatnam", vishakhapatnam="Visakhapatnam")


def nearest(coords, places, radius):
    if not coords:
        return None
    lat, lon = coords
    def distance(name):
        y, x = places[name]
        return (111 * (lat - y)) ** 2 + (111 * cos(radians(lat)) * (lon - x)) ** 2
    closest = min(places, key=distance)
    return closest if distance(closest) <= radius ** 2 else None


def city_at(coords):
    city = nearest(coords, CENTRES, 7)
    if city:
        return city
    return next((c for c, zones in ZONES.items() if nearest(coords, zones, 2.5)), None)


def locate(job, customer, city, provider, provider_city, locality):
    # Job coordinates take precedence if they point to a different service city.
    name = city_at(job) or NAMES.get(city) or city_at(customer)
    if not name and not (job or customer or city):
        name = NAMES.get(provider_city) or city_at(provider)
    if not name:
        return None, None
    zones = ZONES[name]
    area = nearest(job, zones, 2.5)
    if not area and not job:
        # Never return user-entered locality text. Only match allowlisted places.
        area = next((z for z in zones if z.casefold() == locality), None) or nearest(customer, zones, 2.5)
    return name, area or name
