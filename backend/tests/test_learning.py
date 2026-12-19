from fastapi.testclient import TestClient

from auth import create_access_token
from database import SessionLocal
from main import app
from models import Booking, User, Worker, Service, WorkerService

client = TestClient(app)


def headers(account, role="worker"):
    return {"Authorization": "Bearer " + create_access_token(account.id, role)}


def test_learning():
    with SessionLocal() as db:
        worker, other = Worker(full_name="Learner"), Worker(full_name="Other")
        manager = User(full_name="Manager", role="admin")
        db.add_all([worker, other, manager])
        db.commit()
        wid = worker.id
        w, o, admin = headers(worker), headers(other), headers(manager, "admin")
    url = "/learning/admin/lessons"
    body = dict(title="Basics", domain="Plumber", skill="Pipe Fitting", description="Pipes",
                video_url="https://example.org/a.mp4", thumbnail="https://example.org/t.jpg",
                duration=95, objectives=["Identify a fitting"], questions=[dict(prompt=f"Question {i}", options=["A", "B", "C", "D"],
                                             correct=1, translations=dict(explanation="A fitting joins pipes.",
                                                te=dict(prompt=f"ప్రశ్న {i}", options=list("అఆఇఈ"), explanation="కలుపుతుంది."),
                                                hi=dict(prompt=f"प्रश्न {i}", options=list("अआइई"), explanation="जोड़ता है।"))) for i in range(5)])
    assert client.get("/learning/me").status_code == 401
    assert client.get("/learning/me", headers=admin).status_code == 403
    assert client.post(url, headers=w, json=body).status_code == 403
    assert client.post(url, headers=admin, json={**body, "questions": body["questions"][:4]}).status_code == 422
    bad_options = [{**q, "options": ["A", "B", "C"]} for q in body["questions"]]
    assert client.post(url, headers=admin, json={**body, "questions": bad_options}).status_code == 422
    for video in ("https://youtube.com/watch?v=bad", "http://example.org/video.mp4", "file:///demo.mp4"):
        assert client.post(url, headers=admin, json={**body, "video_url": video}).status_code == 422
    lesson = client.post(url, headers=admin, json=body)
    assert lesson.status_code == 201, lesson.text
    lid = lesson.json()["id"]
    path = f"/learning/lessons/{lid}"
    edit = f"{url}/{lid}"

    def me(token=w):
        return client.get("/learning/me", headers=token).json()

    assert lid not in [l["id"] for l in me()["lessons"]]
    assert client.get(url, headers=w).status_code == 403
    assert client.post(path + "/attempts", headers=w, json=dict(revision=1, answers=[1]*5)).status_code == 404
    body["published"] = True
    assert client.put(edit, headers=admin, json=body).status_code == 200
    assert "correct" not in me()["lessons"][0]["questions"][0]

    assert client.put(path + "/progress", headers=w, json=dict(revision=2, seconds=42)).status_code == 200

    def quiz(answers, **kwargs):
        return client.post(path + "/attempts", headers=w,
                           json={"revision": 2, "answers": answers, **kwargs})

    assert quiz([0]*5, score=5).status_code == 422
    assert quiz([1]*4).status_code == 422
    assert quiz([4]*5).status_code == 422
    assert quiz([1]*5, revision=1).status_code == 409
    assert not quiz([1, 1, 0, 0, 0]).json()["passed"]
    assert not me()["certificates"]
    with SessionLocal() as db:
        learner = db.get(Worker, wid)
        learner.city = "Nellore"
        learner.skill = "Plumber"
        customers = [User(full_name="Customer", city="Nellore") for _ in range(3)]
        service = Service(service_name="Pipe Fitting")
        for i in range(6):
            db.add(Booking(user=customers[i % 3], service=service))
        db.commit()
    recommendation = client.get("/learning/demand", headers=w).json()["recommendations"][0]
    assert recommendation["profession"] == "Plumber" and recommendation["lesson_ids"] == [lid]
    result = quiz([1, 1, 0, 1, 0]).json()
    assert result["passed"] and result["percentage"] == 60
    assert result["explanations"][0]["hi"] == "जोड़ता है।"
    assert not client.get("/learning/demand", headers=w).json()["recommendations"]
    assert quiz([1]*5).json()["certificate_id"] == result["certificate_id"]
    assert len(me()["certificates"]) == 1
    assert me()["certificates"][0]["score"] == 3
    record = next(l for l in me()["lessons"] if l["id"] == lid)
    assert len(record["attempts"]) == 3 and record["seconds"] == 42
    assert me()["coins"] == 30
    assert quiz([1]*5).status_code == 200 and me()["coins"] == 30 and me(o)["coins"] == 0
    assert not me(o)["certificates"] and not me(o)["lessons"][0]["attempts"]
    body["published"] = False
    client.put(edit, headers=admin, json=body)
    assert quiz([1]*5).status_code == 404
    assert lid not in [l["id"] for l in me()["lessons"]] and me()["certificates"]


def test_catalog_and_retired_routes():
    from routers.learning import install_catalog

    install_catalog()
    with SessionLocal() as db:
        w = Worker(full_name="Learner")
        db.add(w)
        db.commit()
        auth = headers(w)
    data = client.get("/learning/me?demo=plumbing", headers=auth).json()
    assert data["name"] == "Learner" and not data["certificates"] and data["coins"] == 0
    assert len(data["lessons"]) == 13
    assert {l["profession"] for l in data["lessons"]} == {"Plumber","Electrician","Mechanic","Painter","Carpenter"}
    assert all(l["youtube"] and len(l["questions"]) == 5 and not l["attempts"] for l in data["lessons"])
    assert client.post("/learning/demo/plumbing", headers=auth).status_code == 404
    assert client.get("/learning/practical", headers=auth).status_code == 404
    assert client.get("/learning/practical/admin", headers=auth).status_code == 404
    assert client.post("/learning/practical/slots/1/book", headers=auth).status_code == 404
    assert "/learning/practical" not in client.get("/learning/studio").text


def test_demand():
    with SessionLocal() as db:
        learner = Worker(full_name="Learner", city="Guntur", skill="Plumber")
        provider = Worker(full_name="Provider", skill="Tap and Valve Installation")
        people = [User(full_name="Private", city="guntur") for _ in range(3)]
        db.add_all([learner, provider, *people])
        db.commit()
        token = headers(learner)

        def report():
            result = client.get("/learning/demand", headers=token).json()
            result["areas"] = [a for a in result["areas"] if a["area"] == "Guntur"]
            return result

        for i in range(6):
            db.add(Booking(worker=provider, user=people[i % 3], latitude=16.31+i/1000,
                           longitude=80.45, customer_address="Private"))
            db.commit()
            if i == 1:
                assert not report()["areas"]
        data = report()
        assert "Private" not in str(data)
        assert data["recommendations"][0]["count"] == 6
        assert round(data["areas"][0]["center"][0], 1) == 16.3
        db.add(WorkerService(worker=learner, service=Service(service_name="Tap and Valve Installation")))
        db.commit()
        assert not report()["recommendations"]
        service = Service(service_name="Painting")
        for i in range(10):
            db.add(Booking(user=people[i % 3], service=service))
        db.commit()
        assert report()["areas"][0]["level"] == "High"
        assert not report()["recommendations"]
        learner.skill = "Carpenter"
        db.commit()
        assert not report()["recommendations"]
        for days in (7, 30, 90):
            url = f"/learning/demand?days={days}"
            live = client.get(url, headers=token).json()
            sample = client.get(url + "&sample=true", headers=token).json()
            assert live["days"] == days and not live["demo"]
            assert sample["demo"] and sample["areas"] and sample["days"] == days
            assert all(a["center"] and not a["lesson_ids"] for a in sample["areas"])


def test_language_keys_and_location_filters():
    from datetime import datetime, timedelta
    from learning_models import Question
    from routers.learning import install_catalog
    from services.learning_demo import QUIZ_TEXT
    with SessionLocal() as db:
        worker = Worker(full_name="Test", city="Vijayawada", skill="Mechanic")
        provider = Worker(full_name="Test provider", skill="Plumber")
        clients = [User(full_name="Private", city="Kakinada", location="Sarpavaram") for _ in range(3)]
        db.add_all([worker, provider, *clients])
        db.flush()
        for i, person in enumerate(clients):
            db.add(Booking(user=person, worker=provider, status="completed", final_price=200 + 100*i))
            db.add(Booking(user=person, worker=provider, status="pending",
                           created_at=datetime.utcnow()-timedelta(days=12)))
        db.commit()
        auth = headers(worker)
        catalog = client.get("/learning/me", headers=auth).json()["lessons"]
        assert len(catalog) == 13
        for lesson in catalog:
            for i, q in enumerate(lesson["questions"]):
                assert "correct" not in q and "explanation" not in str(q["translations"])
                row = db.query(Question).filter_by(lesson_id=lesson["id"], position=i).one()
                for lang in ("te", "hi"):
                    options = q["translations"][lang]["options"]
                    assert len(set(options)) == 4
                    assert options[row.correct] == QUIZ_TEXT[lesson["youtube"]][i][lang]["options"][0]
        from sqlalchemy import null
        row.translations = null()
        db.commit()
        install_catalog()
        db.refresh(row)
        assert row.translations["te"]["explanation"]

    def report(**params):
        r = client.get("/learning/demand", headers=auth, params=params)
        assert r.status_code == 200, r.text
        return r.json()
    live = report(city="Kakinada", trade="Plumber", days=7)
    assert live["summary"]["requests"] == live["summary"]["bookings"] == 3
    assert live["summary"]["average_price"] == 300
    assert live["summary"]["top_area"] == "Sarpavaram"
    assert report(city="Kakinada", trade="Plumber", area="Sarpavaram", days=30)["summary"]["requests"] == 6
    assert not report(city="Kakinada", trade="Painter")["areas"]
    assert not report(city="Rajahmundry", trade="Plumber")["areas"]
    assert not report(city="Kakinada", trade="Plumber", area="JNTU Kakinada")["areas"]
    example = report(city="Rajahmundry", trade="Carpenter", sample=True)
    assert example["demo"] and example["areas"] and example["summary"]["average_price"] is None
    assert all(a["profession"] == "Carpenter" for a in example["areas"])
    assert client.get("/learning/demand?city=Guntur&area=Sarpavaram", headers=auth).status_code == 422


def test_local_bookings_to_catalog_certificate():
    """Follow the home screen's recommendation using the shipped Telugu catalog."""
    from learning_models import Lesson
    from routers.learning import install_catalog

    install_catalog()
    with SessionLocal() as db:
        learner = Worker(full_name="Learner", city="Visakhapatnam", skill="Electrician")
        provider = Worker(full_name="Provider", skill="Switchboard Installation")
        customers = [User(full_name="Customer", city=learner.city) for _ in range(3)]
        db.add(learner)
        # The mobile booking form sends a worker ID without a service ID.
        for i in range(5):
            db.add(Booking(user=customers[i % 3], worker=provider, status="pending"))
        db.commit()
        auth = headers(learner)

    demand = client.get("/learning/demand", headers=auth).json()
    suggestion = next(a for a in demand["recommendations"]
                      if a["area"] == "Visakhapatnam" and a["profession"] == "Electrician")
    assert suggestion["center"] and suggestion["count"] >= 5 and not demand["demo"]
    dashboard = client.get("/learning/me", headers=auth).json()
    lesson = next(l for l in dashboard["lessons"] if l["id"] in suggestion["lesson_ids"])
    assert lesson["youtube"] and lesson["language"] == "te-IN"
    assert len(lesson["questions"]) == 5
    assert all(q["translations"]["te"]["prompt"] for q in lesson["questions"])
    with SessionLocal() as db:
        answers = [q.correct for q in db.get(Lesson, lesson["id"]).questions]
    answers[3:] = [(a + 1) % 4 for a in answers[3:]]
    result = client.post(f"/learning/lessons/{lesson['id']}/attempts", headers=auth,
                         json={"revision": lesson["revision"], "answers": answers}).json()
    assert result["percentage"] == 60 and result["passed"]
    certificate, = client.get("/learning/me", headers=auth).json()["certificates"]
    assert certificate["id"] == result["certificate_id"]
    assert certificate["lesson_id"] == lesson["id"]


def test_recommendations_are_local_and_specific_to_each_trade():
    from datetime import datetime, timedelta
    from routers.learning import install_catalog

    install_catalog()
    skills = {
        "Electrician": "Fan Installation and Repair",
        "Plumber": "Water Tank Maintenance",
        "Carpenter": "Wooden Door Fitting",
        "Painter": "Choosing Rollers and Brushes",
        "Mechanic": "Motorcycle Engine Oil Service",
    }
    with SessionLocal() as db:
        customers = [User(full_name="Customer", city="Rajahmundry") for _ in range(3)]
        learner = Worker(full_name="Learner", city="Rajahmundry", skill="Mechanic")
        db.add(learner)
        services = {name: Service(service_name=name) for name in [*skills.values(), "Mechanic", "Engine Tuning"]}
        for service in services.values():
            for i in range(4):
                db.add(Booking(user=customers[i % 3], service=service))
            db.add(Booking(user=customers[0], service=service, status="cancelled"))
            db.add(Booking(user=customers[0], service=service,
                           created_at=datetime.utcnow() - timedelta(days=100)))
        db.commit()
        auth = headers(learner)

        def report(params=None):
            response = client.get("/learning/demand", params=params, headers=auth)
            assert response.status_code == 200
            return response.json()

        assert report()["recommendation_status"] == "limited"
        for name in [*skills.values(), "Mechanic"]:
            db.add(Booking(user=customers[0], service=services[name]))
        for trade, skill in skills.items():
            learner.skill = trade
            db.commit()
            suggestion, = report()["recommendations"]
            assert suggestion["skill"].casefold() == skill.casefold() and suggestion["profession"] == trade
            assert suggestion["level"] == "Medium" and suggestion["count"] == 5
            assert len(suggestion["lesson_ids"]) == 1

        db.add(Booking(user=customers[0], service=services["Engine Tuning"]))
        db.commit()
        tuning = next(a for a in report()["recommendations"] if a["skill"] == "Engine Tuning")
        assert not tuning["lesson_ids"]
        learner.city = "Guntur"
        db.commit()
        assert not report({"city": "Rajahmundry"})["recommendations"]
        assert not report({"sample": "true"})["recommendations"]
        learner.city = None
        db.commit()
        assert report()["recommendation_status"] == "location"
        learner.city, learner.skill = "Rajahmundry", None
        db.commit()
        assert report()["recommendation_status"] == "profession"

