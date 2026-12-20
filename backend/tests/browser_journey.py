"""Opt-in browser + API integration. Run with pytest -s tests/browser_journey.py."""
import json
import os
import statistics
import time
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from playwright.sync_api import sync_playwright

from conftest import complete_booking_via_work_report
from test_work_report_flow import _auth, _available_worker, _register_and_login, client


def test_telugu_booking(monkeypatch):
    root = Path(os.environ.get("WM_WEB_DIST", "../dist")).resolve()
    assert (root / "index.html").is_file(), "Export Expo web first"
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_offline")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "offline-only")
    uid, customer = _register_and_login("user")
    wid, worker = _available_worker()
    updated = client.put(f"/workers/{wid}", headers=_auth(worker),
                         json={"skill": "Plumber", "hourly_rate": 450})
    assert updated.status_code == 200
    name = updated.json()["full_name"]
    queries, created, profiles = [], [], []
    origin = "http://127.0.0.1:8891"
    cors = {"access-control-allow-origin": origin, "access-control-allow-credentials": "true",
            "access-control-allow-methods": "GET, POST, OPTIONS",
            "access-control-allow-headers": "authorization, content-type, accept"}

    def handle(route):
        req = route.request
        url = urlsplit(req.url)
        if url.netloc == "127.0.0.1:8891":
            path = (root / (unquote(url.path).lstrip("/") or "index")).resolve()
            if not path.suffix:
                path = path.with_suffix(".html")
            if root in path.parents and path.is_file():
                return route.fulfill(path=path)
            return route.fulfill(status=404)
        if url.netloc != "127.0.0.1:8000" or url.path.startswith(("/ai", "/socket.io")):
            return route.abort()
        if req.method == "OPTIONS":
            return route.fulfill(status=204, headers=cors)
        headers = {k:v for k,v in req.headers.items() if k in ("authorization", "content-type")}
        response = client.request(req.method, url.path + "?" + url.query,
                                  headers=headers, content=req.post_data_buffer)
        if url.path == "/workers/smart-match":
            queries.append(parse_qs(url.query).get("q", [""])[0])
        if url.path == f"/workers/{wid}" and response.is_success:
            profiles.append(response.json()["id"])
        if url.path == "/bookings/" and req.method == "POST":
            assert response.is_success, response.status_code
            created.append(response.json())
        route.fulfill(body=response.content, status=response.status_code,
                      headers=cors, content_type="application/json")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 360, "height": 800})
        page.set_default_timeout(8000)
        # Capture browser utterances without requiring speakers or installed voices.
        page.add_init_script("""
          window.spoken = [];
          window.stops = 0;
          Object.defineProperty(window, 'speechSynthesis', {value: {
            getVoices: () => ['en-IN','hi-IN','te-IN'].map(lang => ({lang})),
            speak: msg => window.spoken.push([msg.lang, msg.text]),
            cancel: () => window.stops++
          }});
          window.SpeechSynthesisUtterance = class { constructor(text) {this.text = text} };
        """)
        page.route("**/*", handle)
        page.goto(origin)
        page.get_by_text("తెలుగు", exact=True).click()
        page.get_by_text("లాగిన్", exact=True).wait_for()
        assert page.evaluate("localStorage.app_ui_language") == "te"
        page.evaluate("value=>sessionStorage.setItem('workmithra:auth',value)",
                      json.dumps(dict(role="user", id=uid, token=customer)))
        page.goto(origin + "/homePage")
        page.get_by_text("దాటండి", exact=True).click()
        page.get_by_text(name, exact=True).wait_for()
        times = []
        for q in ["ప్లంబర్", "Plumber"] * 5 + ["ప్లంబర్"]:
            start = time.perf_counter()
            with page.expect_response(lambda r: "/workers/smart-match" in r.url and r.status == 200):
                page.locator("input").first.fill(q)
            assert queries[-1] == q
            page.get_by_text(name, exact=True).wait_for()
            page.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
            times.append(round(1000 * (time.perf_counter() - start), 1))
        print("Search ms", times, "warm median", statistics.median(times[1:]),
              "warm p95", max(times[1:]))
        assert max(times) < 2000, "A rendered search took at least two seconds"
        assert page.evaluate("document.documentElement.scrollWidth") <= 360
        page.get_by_text("వినండి", exact=True).first.click()
        assert page.evaluate("window.spoken") == [["te-IN", "దొరికిన పనివారి సంఖ్య 1"]]
        page.get_by_text("ఆపండి", exact=True).first.click()
        assert page.evaluate("window.stops") == 1
        # With no installed voice, check real decoded output in the audio graph.
        page.evaluate("""() => {
          speechSynthesis.getVoices = () => [];
          const start = AudioBufferSourceNode.prototype.start;
          window.audioCheck = {started: 0, ended: 0, signal: false};
          AudioBufferSourceNode.prototype.start = function (...args) {
            const check = window.audioCheck;
            check.started++;
            const meter = this.context.createAnalyser();
            this.connect(meter);
            const samples = new Float32Array(meter.fftSize);
            const poll = setInterval(() => {
              meter.getFloatTimeDomainData(samples);
              if (samples.some(s => Math.abs(s) > 0.01)) check.signal = true;
            }, 25);
            this.addEventListener('ended', () => {
              clearInterval(poll);
              check.ended++;
            });
            return start.apply(this, args);
          };
        }""")
        page.get_by_text("వినండి", exact=True).first.click()
        page.wait_for_function("audioCheck.signal && audioCheck.started >= 2 && audioCheck.ended === audioCheck.started",
                               timeout=15000)

        page.get_by_text("వివరాలు", exact=True).first.click()
        page.get_by_text("పనివారి వివరాలు", exact=True).wait_for()
        page.get_by_text("బుకింగ్", exact=True).first.click()
        assert wid in profiles
        page.locator("input[type=date]").fill(str(date.today() + timedelta(days=2)))
        page.locator("input[type=time]").fill("12:30")
        page.get_by_placeholder("గమనిక (ఐచ్ఛికం)").fill("Fix sink")
        with page.expect_response(lambda r: "/bookings/" in r.url and r.request.method == "POST"):
            page.get_by_text("ఇప్పుడే బుక్ చేయండి", exact=True).click()
        browser.close()
    assert len(created) == 1 and created[0]["worker_id"] == wid
    assert created[0]["status"] == "pending"
    bid = created[0]["id"]
    accepted = client.put(f"/bookings/{bid}", json={"status":"upcoming"}, headers=_auth(worker))
    assert accepted.json()["status"] == "upcoming"
    completed = complete_booking_via_work_report(customer, worker, wid, client, bid)
    assert completed["status"] == "completed"
    review = client.post("/reviews/", headers=_auth(customer), json={
        "worker_id":wid, "booking_id":bid, "rating":5, "review_text":"బాగా చేశారు", "images":[]})
    assert review.status_code == 200 and review.json()["reviewer_role"] == "user"
    assert review.json()["rating"] == 5
