from datetime import datetime
from pathlib import Path
from fastapi.responses import FileResponse
from sqlalchemy.exc import IntegrityError
from urllib.parse import urlparse, parse_qs
import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StrictInt, model_validator
from sqlalchemy.orm import Session

from auth import require_role
from database import SessionLocal, get_db
from learning_models import CourseInfo, Reward, Attempt, Certificate, Domain, Lesson, Progress, Question
from models import Worker
from services.skill_demand import demand, skill_key, profession, summarize, recommendations, trade_for
from services.demand_places import CENTRES, ZONES
from services.learning_demo import courses, sample_demand, CATALOG


def scope(lesson):
    return lesson.info.demo if lesson.info else ""


def youtube(url):
    parsed = urlparse(str(url))
    if parsed.hostname in ("youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"):
        video = (parse_qs(parsed.query).get("v", [""])[0] if parsed.path == "/watch"
                 else parsed.path.split("/")[-1])
        if re.fullmatch(r"[A-Za-z0-9_-]{11}", video):
            return video
    return None


router = APIRouter()
DB = Annotated[Session, Depends(get_db)]
Admin = Annotated[dict, Depends(require_role("admin"))]
WorkerToken = Annotated[dict, Depends(require_role("worker"))]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


Label = Annotated[str, Field(min_length=1, max_length=100)]
Option = Annotated[str, Field(min_length=1, max_length=300)]


class QuestionText(Input):
    prompt: str = Field(min_length=1, max_length=600)
    options: list[Option] = Field(min_length=4, max_length=4)

    @model_validator(mode="after")
    def validate_options(self):
        if len(set(o.casefold() for o in self.options)) != len(self.options):
            raise ValueError("Options must be distinct")
        return self


class LocalizedText(QuestionText):
    explanation: str = Field(min_length=1, max_length=1000)


class Translations(Input):
    explanation: str = Field(min_length=1, max_length=1000)
    te: LocalizedText
    hi: LocalizedText


class QuizItem(QuestionText):
    translations: Translations
    correct: StrictInt

    @model_validator(mode="after")
    def validate_index(self):
        if not 0 <= self.correct < len(self.options):
            raise ValueError("Correct answer must be a zero-based option index")
        return self


class Content(Input):
    domain: Label
    skill: Label
    level: Literal["Beginner", "Intermediate", "Advanced"] = "Beginner"
    title: str = Field(min_length=1, max_length=160)
    description: str = Field(min_length=1, max_length=3000)
    objectives: list[Option] = Field(min_length=1, max_length=6)
    language: Literal["te-IN"] = "te-IN"
    video_url: HttpUrl
    thumbnail: HttpUrl
    duration: StrictInt = Field(gt=0, le=86400)
    published: bool = False
    questions: list[QuizItem] = Field(min_length=5, max_length=5)

    @model_validator(mode="after")
    def validate_content(self):
        for url in (self.video_url, self.thumbnail):
            if url.scheme != "https" or url.username or url.password:
                raise ValueError("Use HTTPS media URLs without embedded credentials")
        if not youtube(self.video_url) and not (self.video_url.path or "").lower().endswith((".mp4", ".m4v", ".m3u8", ".webm")):
            raise ValueError("Use a YouTube watch link or direct MP4, M4V, WebM or HLS URL")
        if len({q.prompt.casefold() for q in self.questions}) != 5:
            raise ValueError("Provide five distinct questions")
        for lang in ("te", "hi"):
            if len({getattr(q.translations, lang).prompt.casefold() for q in self.questions}) != 5:
                raise ValueError("Translate all five distinct questions")
        return self


class Revision(Input):
    revision: StrictInt = Field(gt=0)


class Playback(Revision):
    seconds: StrictInt = Field(ge=0, le=86400)
    watched: bool = False


class Submission(Revision):
    answers: list[StrictInt] = Field(min_length=5, max_length=5)


def serialize(lesson, admin=False):
    data = {k: getattr(lesson, k) for k in Content.model_fields if k not in ("domain", "questions", "objectives", "level")}
    questions = []
    for q in lesson.questions:
        item = dict(prompt=q.prompt, options=q.options)
        if admin:
            item.update(correct=q.correct, translations=q.translations)
        elif q.translations:
            item["translations"] = {
                lang: {key: q.translations[lang][key] for key in ("prompt", "options")}
                for lang in ("te", "hi")
            }
        questions.append(item)
    return dict(id=lesson.id, demo=scope(lesson), level=lesson.info.level if lesson.info else "Beginner",
                profession=profession(lesson.domain.name), youtube=youtube(lesson.video_url),
                objectives=lesson.info.objectives if lesson.info else [], revision=lesson.revision, domain=lesson.domain.name,
                questions=questions, **data)


@router.get("/studio", include_in_schema=False)
def studio():
    return FileResponse(Path(__file__).resolve().parents[1] / "learning_studio.html")


@router.get("/admin/lessons")
def manage(db: DB, admin: Admin):
    return [serialize(row, True) for row in db.query(Lesson).order_by(Lesson.id)]


def save(db, lesson, content, *, seed=False):
    domain = db.query(Domain).filter_by(name=content.domain).first()
    lesson.domain = domain or Domain(name=content.domain)
    if not lesson.info:
        lesson.info = CourseInfo()
    lesson.info.objectives = content.objectives
    lesson.info.level = content.level
    for key, value in content.model_dump(mode="json", exclude={"domain", "questions", "objectives", "level"}).items():
        setattr(lesson, key, value)
    for i, item in enumerate(content.questions):
        if i == len(lesson.questions):
            lesson.questions.append(Question(position=i))
        q = lesson.questions[i]
        q.prompt, q.options, q.correct = item.prompt, item.options, item.correct
        q.translations = item.translations.model_dump()
    db.add(lesson)
    if seed:
        db.flush()
        return
    db.commit()
    return serialize(lesson, True)


@router.post("/admin/lessons", status_code=201)
def create(content: Content, db: DB, admin: Admin):
    return save(db, Lesson(), content)


@router.put("/admin/lessons/{lesson_id}")
def edit(lesson_id: int, content: Content, db: DB, admin: Admin):
    lesson = db.query(Lesson).filter_by(id=lesson_id).with_for_update(of=Lesson).first()
    if not lesson:
        raise HTTPException(404, "Lesson not found")
    lesson.revision += 1
    return save(db, lesson, content)


def complete(lesson):
    return (lesson and lesson.published and lesson.video_url and lesson.thumbnail
            and lesson.title and lesson.description and lesson.skill and lesson.duration > 0
            and lesson.language == "te-IN" and len(lesson.questions) == 5
            and all(0 <= q.correct < len(q.options) and len(q.options) == 4 and q.prompt
                    for q in lesson.questions))


@router.get("/demand")
def local_demand(db: DB, token: WorkerToken, days: Literal["7", "30", "90"] = "90",
                 sample: bool = False, city: str | None = None, area: str | None = None,
                 trade: str | None = None, skill: str | None = None):
    if city and city not in CENTRES or trade and trade not in CATALOG:
        raise HTTPException(422, "Unknown city or profession")
    if area and (not city or area not in (*ZONES[city], city)):
        raise HTTPException(422, "Unknown area for this city")
    period = int(days)
    if sample and not city:
        city = next(iter(CENTRES))
    if sample:
        data = sample_demand(period, city)
    else:
        worker = db.get(Worker, int(token["sub"]))
        data = demand(db, worker, period, city)
    locations = [dict(city=c, center=p, zones=ZONES[c]) for c, p in CENTRES.items()]
    # Sample and empty maps have no lesson links. Avoid holding a pooled
    # connection while loading the whole course catalog for those requests.
    catalog, earned = [], []
    if not sample and data["areas"]:
        catalog = [l for l in db.query(Lesson).filter_by(published=True) if not scope(l) and complete(l)]
        earned = (db.query(Certificate).outerjoin(CourseInfo, Certificate.lesson_id == CourseInfo.lesson_id)
                  .filter(Certificate.worker_id == worker.id, (CourseInfo.demo == "") | CourseInfo.demo.is_(None))).all()
    completed = {c.lesson_id for c in earned}
    known = {skill_key(c.skill) for c in earned}
    filtered = []
    for a in data["areas"]:
        key = skill_key(a["skill"])
        exact = [l for l in catalog if skill_key(l.skill) == key]
        category = trade_for(key, catalog, CATALOG) or profession(key)
        a["profession"] = a.get("profession") or category
        if trade and a["profession"] != trade:
            continue
        match = exact
        if not match:
            words = set(re.findall(r"\w+", key)) - {"work", "repair", "installation", "service", "and"}
            match = [l for l in catalog if profession(l.domain.name) == category and
                     (profession(key) == category or words.intersection(skill_key(l.skill).split()))]
        a["lesson_ids"] = [] if sample else [l.id for l in match
                                             if l.id not in completed and skill_key(l.skill) not in known]
        a["gap"] = a["gap"] and key not in known
        filtered.append(a)
    skills = sorted({a["skill"] for a in filtered})
    rows = [a for a in filtered if (not area or a["area"] == area) and (not skill or a["skill"] == skill)]
    summary = summarize(rows)
    suggestions, status = ([], "limited") if sample else recommendations(worker, rows, catalog, earned, CATALOG)
    return dict(location=data["location"], areas=rows, days=period, demo=sample, skills=skills,
                courses={l.id: l.title for l in catalog}, locations=locations, summary=summary,
                recommendations=suggestions, recommendation_status=status)


@router.get("/me")
def dashboard(db: DB, token: WorkerToken):
    wid = int(token["sub"])
    lessons = [l for l in db.query(Lesson).filter_by(published=True).order_by(Lesson.skill, Lesson.id)
               if not scope(l) and complete(l)]
    ids = {i for (i,) in db.query(CourseInfo.lesson_id).filter(CourseInfo.demo != "")}
    progress = {p.lesson_id: p for p in db.query(Progress).filter_by(worker_id=wid)}
    history = {}
    for a in db.query(Attempt).filter_by(worker_id=wid).order_by(Attempt.id.desc()):
        history.setdefault(a.lesson_id, []).append(dict(score=a.score, date=a.created_at,
                                                        revision=a.revision))
    result = []
    for lesson in lessons:
        p = progress.get(lesson.id)
        current = p and p.revision == lesson.revision
        result.append(dict(**serialize(lesson), seconds=p.seconds if current else 0,
                           watched=p.watched if current else False,
                           attempts=history.get(lesson.id, [])))
    certificates = [dict(id=c.id, name=c.name, title=c.title, skill=c.skill,
                         date=c.issued.date(), score=c.score, lesson_id=c.lesson_id)
                    for c in db.query(Certificate).filter_by(worker_id=wid)
                    .order_by(Certificate.issued.desc()) if c.lesson_id not in ids]
    worker = db.get(Worker, wid)
    rewards = [dict(title=title, milestone=r.milestone, coins=r.coins, date=r.earned.date())
               for r, title in db.query(Reward, Lesson.title).join(Lesson, Reward.lesson_id == Lesson.id)
               .filter(Reward.worker_id == wid).order_by(Reward.earned.desc()) if r.lesson_id not in ids]
    return dict(lessons=result, certificates=certificates, name=worker.full_name,
                profession=worker.skill or "Worker", rewards=rewards, coins=sum(r["coins"] for r in rewards))


def active_lesson(db, lesson_id, revision):
    lesson = (db.query(Lesson).filter_by(id=lesson_id)
              .with_for_update(read=True, of=Lesson).first())
    if not complete(lesson) or scope(lesson):
        raise HTTPException(404, "Lesson unavailable. Refresh your lessons.")
    if lesson.revision != revision:
        raise HTTPException(409, "Lesson changed. Refresh before continuing.")
    return lesson


@router.put("/lessons/{lesson_id}/progress")
def playback(lesson_id: int, body: Playback, db: DB, token: WorkerToken):
    lesson = active_lesson(db, lesson_id, body.revision)
    wid = int(token["sub"])
    db.query(Worker).filter_by(id=wid).with_for_update().one()
    row = db.query(Progress).filter_by(worker_id=wid, lesson_id=lesson_id).first()
    if not row:
        row = Progress(worker_id=wid, lesson_id=lesson_id)
        db.add(row)
    if row.revision != lesson.revision:
        row.revision, row.seconds, row.watched = lesson.revision, 0, False
    row.seconds = max(row.seconds, min(body.seconds, lesson.duration))
    row.watched = row.watched or body.watched
    db.commit()
    return dict(seconds=row.seconds, watched=row.watched)


@router.post("/lessons/{lesson_id}/attempts")
def submit(lesson_id: int, body: Submission, db: DB, token: WorkerToken):
    lesson = active_lesson(db, lesson_id, body.revision)
    wid = int(token["sub"])
    worker = db.query(Worker).filter_by(id=wid).with_for_update().one()
    score, certificate = grade(db, wid, lesson, body.answers,
                               worker.full_name, datetime.utcnow())
    explanations = [dict(en=q.translations["explanation"],
                         te=q.translations["te"]["explanation"],
                         hi=q.translations["hi"]["explanation"]) if q.translations else {}
                    for q in lesson.questions]
    correct = [q.correct for q in lesson.questions]
    db.commit()
    return dict(score=score, explanations=explanations, percentage=score * 20, passed=score >= 3,
                correct=correct,
                certificate_id=certificate.id if certificate else None)


def grade(db, wid, lesson, answers, name, when):
    lesson_id = lesson.id
    score = 0
    for index, question in zip(answers, lesson.questions):
        if not 0 <= index < len(question.options):
            raise HTTPException(422, "Invalid answer option")
        score += int(index == question.correct)
    attempt = Attempt(worker_id=wid, lesson_id=lesson_id, revision=lesson.revision, created_at=when,
                      answers=answers, score=score)
    db.add(attempt)
    db.flush()
    certificate = None
    if score >= 3:
        certificate = db.query(Certificate).filter_by(worker_id=wid, lesson_id=lesson_id).first()
        if not certificate:
            certificate = Certificate(worker_id=wid, lesson_id=lesson_id, attempt_id=attempt.id,
                                      name=name, issued=when, title=lesson.title,
                                      skill=lesson.skill, score=score)
            db.add(certificate)
            db.flush()
        reward(db, wid, lesson_id, score, when)
    return score, certificate


def reward(db, wid, lid, score, when):
    for milestone, minimum, coins in [("Course passed", 3, 20), ("Perfect quiz", 5, 10)]:
        if score < minimum:
            continue
        key = dict(worker_id=wid, lesson_id=lid, milestone=milestone)
        if not db.query(Reward.id).filter_by(**key).first():
            db.add(Reward(**key, coins=coins, earned=when))
            db.flush()


def install_catalog():
    """Seed content only. Never reset existing publications or create worker activity."""
    with SessionLocal() as db:
        localized = {}
        for trade in CATALOG:
            for raw in courses(trade):
                for item in raw["questions"]:
                    localized[item["prompt"], tuple(item["options"]), item["correct"]] = item["translations"]
                key = "catalog-" + youtube(raw["video_url"])
                if db.query(CourseInfo.lesson_id).filter_by(seed_key=key).first():
                    continue
                existing = db.query(Lesson).filter_by(video_url=raw["video_url"]).all()
                if any(not scope(row) for row in existing):
                    continue
                try:
                    save(db, Lesson(info=CourseInfo(seed_key=key)), Content(**raw), seed=True)
                    db.commit()
                except IntegrityError:
                    db.rollback()
                    if not db.query(CourseInfo).filter_by(seed_key=key).first():
                        raise
        # Only backfill an exact English question and option order. Do not bump
        # revisions, reset progress or replace an administrator's translations.
        for q in db.query(Question).filter(Question.translations.is_(None)):
            match = localized.get((q.prompt, tuple(q.options), q.correct))
            if match:
                q.translations = match
        db.commit()
        # Grant historical awards only for genuine passing attempts.
        from sqlalchemy import func
        for milestone, minimum in [("Course passed", 3), ("Perfect quiz", 5)]:
            missing = (db.query(Attempt.worker_id, Attempt.lesson_id, func.min(Attempt.created_at))
                       .outerjoin(CourseInfo, CourseInfo.lesson_id == Attempt.lesson_id)
                       .filter((CourseInfo.demo == "") | CourseInfo.demo.is_(None),
                               Attempt.score >= minimum,
                               ~db.query(Reward).filter(Reward.worker_id == Attempt.worker_id,
                                                        Reward.lesson_id == Attempt.lesson_id,
                                                        Reward.milestone == milestone).exists())
                       .group_by(Attempt.worker_id, Attempt.lesson_id))
            for wid, lid, when in missing.all():
                reward(db, wid, lid, minimum, when)
        db.commit()
