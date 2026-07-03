from flask import Flask, request, jsonify, render_template
import urllib.request
import urllib.parse
import json
import time
import os

app = Flask(__name__)

API_KEY = os.environ.get("GOOGLE_API_KEY", "")

DEFAULT_RADIUS_KM = 10

MESSAGGIO = (
    "Ciao {nome}! Ho provato a cercarvi su Google per mandare il link a un amico "
    "e ho visto che non avete un sito. Capita spesso che la gente non trovi le "
    "attività così — posso farvi qualcosa di semplice, sono di Chieri. "
    "Vi mando qualche esempio?"
)


def geocode(city):
    params = urllib.parse.urlencode({
        "address": city + ", Italia",
        "key": API_KEY,
        "language": "it"
    })
    url = f"https://maps.googleapis.com/maps/api/geocode/json?{params}"
    with urllib.request.urlopen(url) as r:
        data = json.loads(r.read())
    results = data.get("results", [])
    if not results:
        return None, None
    loc = results[0]["geometry"]["location"]
    return loc["lat"], loc["lng"]


def search_nearby_page(categoria, lat, lng, radius_m, page_token=None):
    params = {"key": API_KEY, "language": "it"}
    if page_token:
        params["pagetoken"] = page_token
    else:
        params["keyword"]  = categoria
        params["location"] = f"{lat},{lng}"
        params["radius"]   = radius_m
    url = "https://maps.googleapis.com/maps/api/place/nearbysearch/json?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url) as r:
        return json.loads(r.read())


def search_city_page(categoria, city, page_token=None):
    params = {"key": API_KEY, "language": "it", "region": "it"}
    if page_token:
        params["pagetoken"] = page_token
    else:
        params["query"] = f"{categoria} {city}"
    url = "https://maps.googleapis.com/maps/api/place/textsearch/json?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url) as r:
        return json.loads(r.read())


def fetch_all_pages(first_call, next_call):
    all_results = []
    data = first_call()
    all_results.extend(data.get("results", []))
    next_token = data.get("next_page_token")
    pages = 1
    while next_token and pages < 3:
        time.sleep(2)
        data = next_call(next_token)
        all_results.extend(data.get("results", []))
        next_token = data.get("next_page_token")
        pages += 1
    return all_results


def get_place_details(place_id):
    params = urllib.parse.urlencode({
        "place_id": place_id,
        "fields": "name,formatted_address,formatted_phone_number,website",
        "key": API_KEY,
        "language": "it"
    })
    url = f"https://maps.googleapis.com/maps/api/place/details/json?{params}"
    with urllib.request.urlopen(url) as r:
        data = json.loads(r.read())
    return data.get("result", {})


def clean_number(number):
    for ch in [" ", "-", "(", ")", "+"]:
        number = number.replace(ch, "")
    return number


def is_mobile(number):
    if not number:
        return False
    c = clean_number(number)
    if c.startswith("393") and len(c) >= 12:
        return True
    if c.startswith("3") and len(c) == 10:
        return True
    return False


def build_wa_number(number):
    c = clean_number(number)
    if c.startswith("393"):
        return c
    if c.startswith("3") and len(c) == 10:
        return "39" + c
    return c


def build_wa_link(number, nome):
    wa_number = build_wa_number(number)
    message = MESSAGGIO.format(nome=nome)
    encoded = urllib.parse.quote(message)
    return f"https://wa.me/{wa_number}?text={encoded}"


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/search", methods=["POST"])
def search():
    body      = request.get_json()
    categoria = body.get("categoria", "").strip()
    city      = body.get("city", "Chieri TO").strip()
    mode      = body.get("mode", "area")
    radius_km = int(body.get("radius_km", DEFAULT_RADIUS_KM))
    contacted = set(body.get("contacted", []))

    if not categoria:
        return jsonify({"error": "Categoria obbligatoria"}), 400

    try:
        if mode == "area":
            lat, lng = geocode(city)
            if lat is None:
                return jsonify({"error": f"Impossibile trovare '{city}'"}), 400
            places = fetch_all_pages(
                lambda: search_nearby_page(categoria, lat, lng, radius_km * 1000),
                lambda t: search_nearby_page(categoria, lat, lng, radius_km * 1000, page_token=t)
            )
        else:
            places = fetch_all_pages(
                lambda: search_city_page(categoria, city),
                lambda t: search_city_page(categoria, city, page_token=t)
            )
    except Exception as e:
        return jsonify({"error": str(e)}), 500

    leads   = []
    skipped = 0
    seen    = set()

    for place in places:
        place_id = place.get("place_id")
        if not place_id or place_id in seen:
            continue
        seen.add(place_id)

        if place_id in contacted:
            skipped += 1
            continue

        try:
            details = get_place_details(place_id)
        except Exception:
            continue

        name    = details.get("name") or place.get("name", "N/A")
        address = details.get("formatted_address") or place.get("formatted_address", "N/A")
        phone   = details.get("formatted_phone_number", "")
        website = details.get("website", "")

        if not website and is_mobile(phone):
            leads.append({
                "place_id":  place_id,
                "nome":      name,
                "indirizzo": address,
                "telefono":  phone,
                "wa_link":   build_wa_link(phone, name)
            })

    return jsonify({"leads": leads, "skipped": skipped})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
