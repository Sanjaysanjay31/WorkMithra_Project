"""Opt-in Chrome check with real installed voices and the offline audio graph.
Use the existing browser_journey.py export prerequisites. No hosted APIs.
"""
import json
import os
from datetime import date, time
from pathlib import Path
from urllib.parse import unquote, urlsplit

from playwright.sync_api import sync_playwright

from database import SessionLocal
from models import Booking, User, Worker
from test_work_report_flow import _available_worker, client


def test_worker_voice(tmp_path):
    root = Path(os.environ.get("WM_WEB_DIST", "../dist")).resolve()
    assert (root / "index.html").exists()
    wid, token = _available_worker()
    with SessionLocal() as db:
        worker = db.get(Worker, wid)
        worker.skill = "Plumber"
        for name, status, price in [("Test One", "work_reported", 450),
                                    ("Test Two", "client_confirmed", 950),
                                    ("Test Four", "pending", 810),
                                    ("Test Three", "completed", 700)]:
            db.add(Booking(user=User(full_name=name), worker=worker, status=status,
                           booking_date=date(2027, 1, 9), booking_time=time(14, 30),
                           problem_description="Plumber", final_price=price))
        db.commit()

    origin = "http://127.0.0.1:8891"
    cors = {"access-control-allow-origin": origin, "access-control-allow-credentials": "true",
            "access-control-allow-methods": "GET, POST, PUT, OPTIONS",
            "access-control-allow-headers": "authorization, content-type, accept"}

    def route_request(route):
        req = route.request
        url = urlsplit(req.url)
        if url.netloc == "127.0.0.1:8891":
            file = (root / (unquote(url.path).lstrip("/") or "index")).resolve()
            if not file.suffix:
                file = file.with_suffix(".html")
            if root in file.parents and file.is_file():
                return route.fulfill(path=file)
            return route.fulfill(status=404)
        if url.netloc != "127.0.0.1:8000" or url.path.startswith(("/ai", "/socket.io")):
            return route.abort()
        if req.method == "OPTIONS":
            return route.fulfill(status=204, headers=cors)
        response = client.request(req.method, url.path + "?" + url.query,
                                  headers={k:v for k,v in req.headers.items() if k in ("authorization","content-type")},
                                  content=req.post_data_buffer)
        route.fulfill(body=response.content, status=response.status_code,
                      headers=cors, content_type="application/json")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width":360, "height":800})
        page.set_default_timeout(20000)
        page.route("**/*", route_request)
        # Observe real speech events and nonzero Web Audio samples without
        # installing mock voices or changing the OS audio settings.
        page.add_init_script("""
          window.logVoice = [];
          window.signal = false;
          const speak = speechSynthesis.speak.bind(speechSynthesis);
          speechSynthesis.speak = message => {
            logVoice.push([message.lang, message.text, message.voice.name]);
            message.addEventListener('start', () => logVoice.push('start'));
            message.addEventListener('end', () => logVoice.push('end'));
            message.addEventListener('error', e => logVoice.push(e.error));
            speak(message);
          };
          speechSynthesis.getVoices();
          const start = AudioBufferSourceNode.prototype.start;
          AudioBufferSourceNode.prototype.start = function(...args) {
            const meter = this.context.createAnalyser();
            this.connect(meter);
            const data = new Float32Array(meter.fftSize);
            const interval = setInterval(() => {
              meter.getFloatTimeDomainData(data);
              if (data.some(x => Math.abs(x) > 0.01)) window.signal = true;
            }, 30);
            this.addEventListener('ended', () => clearInterval(interval));
            return start.apply(this, args);
          };
        """)
        page.goto(origin)
        page.evaluate("s=>sessionStorage.setItem('workmithra:auth',s)",
                      json.dumps(dict(role="worker", id=wid, token=token)))
        page.goto(origin + "/worker_bookings")
        text = lambda value: page.get_by_text(value, exact=True)
        text("Test One").wait_for()
        print("Browser voices",page.evaluate("speechSynthesis.getVoices().map(v=>v.lang)"))
        for width in (1280,360):
            page.set_viewport_size(dict(width=width,height=840))
            page.wait_for_timeout(400)
            buttons = page.get_by_role("button",name="Listen",exact=True)
            assert buttons.count() == 3
            size = buttons.first.bounding_box()
            print(width, size)
            assert 36 <= size["height"] <= 44 and 44 <= size["width"] <= 110
            assert page.evaluate("document.documentElement.scrollWidth") <= width
            page.screenshot(path=str(tmp_path/f"requests-{width}.png"))
        print("Screens", tmp_path)
        for selector, listen, stop, past, present, code in [
            ("English","Listen","Stop","Past Requests","Present Requests","en"),
            ("తెలుగు","వినండి","ఆపండి","గత అభ్యర్థనలు","ప్రస్తుత అభ్యర్థనలు","te"),
            ("हिन्दी","सुनें","रोकें","पिछले अनुरोध","मौजूदा अनुरोध","hi"),
        ]:
            text(selector).click()
            page.evaluate("window.signal=false; window.logVoice=[]")
            text(listen).first.click()
            text(stop).wait_for()
            page.wait_for_function("signal || logVoice.includes('start')")
            text(listen).first.click()
            assert text(stop).count() == 1
            text(stop).click()
            assert text(listen).count() == 3
            text(past).click()
            text("Test Three").wait_for()
            page.evaluate("window.signal=false; window.logVoice=[]")
            text(listen).click()
            text(stop).wait_for()
            text(listen).wait_for(timeout=45000)
            log, signal = page.evaluate("[logVoice,signal]")
            print(code, log, "offline audio", signal)
            assert signal or ("start" in log and "end" in log)
            if log:
                assert "Test Three" in log[0][1] and "700" in log[0][1]
            text(present).click()
        # Activate with a user gesture, then exercise a real status change.
        text("English").click()
        page.evaluate("window.signal=false; window.logVoice=[]")
        page.get_by_label("Enable voice alerts", exact=True).click()
        page.wait_for_function("logVoice.includes('end') || signal")
        page.evaluate("window.signal=false; window.logVoice=[]")
        with page.expect_response(lambda r: r.request.method == "PUT" and "/bookings/" in r.url) as update:
            text("Decline").click()
        assert update.value.ok
        page.wait_for_function("signal || logVoice.includes('start')")
        print("Auto alert", page.evaluate("logVoice"))
        if page.evaluate("logVoice.length"):
            assert "Rejected" in page.evaluate("logVoice[0][1]")
        page.get_by_label("Disable voice alerts", exact=True).click()
        page.reload()
        text("Test One").wait_for()
        assert page.evaluate("logVoice.length") == 0
        browser.close()
