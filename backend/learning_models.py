"""Registered before main's additive metadata.create_all migration."""
from datetime import datetime
from uuid import uuid4

from sqlalchemy import (Boolean, CheckConstraint, Column, DateTime, ForeignKey,
                        Index, Integer, JSON, String, Text, UniqueConstraint)
from sqlalchemy.orm import relationship

from database import Base


class Domain(Base):
    __tablename__ = "learning_domains"
    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False, unique=True)


class CourseInfo(Base):
    """One skill per short course. Legacy lessons without metadata remain live."""
    __tablename__ = "learning_course_info"
    lesson_id = Column(Integer, ForeignKey("learning_lessons.id"), primary_key=True)
    objectives = Column(JSON, nullable=False)
    level = Column(String(20), nullable=False, default="Beginner")
    demo = Column(String(20), nullable=False, default="", index=True)
    seed_key = Column(String(64), unique=True)


class DemoEnrollment(Base):
    __tablename__ = "learning_demo_enrollments"
    worker_id = Column(Integer, ForeignKey("workers.id"), primary_key=True)
    demo = Column(String(20), primary_key=True)


class Lesson(Base):
    __tablename__ = "learning_lessons"
    id = Column(Integer, primary_key=True)
    domain_id = Column(Integer, ForeignKey("learning_domains.id"), nullable=False, index=True)
    domain = relationship(Domain, lazy="joined", innerjoin=True)
    skill = Column(String(100), nullable=False, index=True)
    title = Column(String(160), nullable=False)
    description = Column(Text, nullable=False)
    language = Column(String(8), nullable=False)
    video_url = Column(Text, nullable=False)
    thumbnail = Column(Text, nullable=False)
    duration = Column(Integer, nullable=False)
    published = Column(Boolean, nullable=False, default=False, index=True)
    revision = Column(Integer, nullable=False, default=1)
    info = relationship(CourseInfo, uselist=False, lazy="selectin", cascade="all, delete-orphan")
    questions = relationship("Question", order_by="Question.position", lazy="selectin",
                             cascade="all, delete-orphan")


class Question(Base):
    __tablename__ = "learning_questions"
    __table_args__ = (UniqueConstraint("lesson_id", "position"),
                      CheckConstraint("position BETWEEN 0 AND 4"))
    id = Column(Integer, primary_key=True)
    lesson_id = Column(Integer, ForeignKey("learning_lessons.id"), nullable=False)
    position = Column(Integer, nullable=False)
    prompt = Column(Text, nullable=False)
    options = Column(JSON, nullable=False)
    correct = Column(Integer, nullable=False)
    translations = Column(JSON, nullable=True)


class WorkerLesson:
    worker_id = Column(Integer, ForeignKey("workers.id"), nullable=False)
    lesson_id = Column(Integer, ForeignKey("learning_lessons.id"), nullable=False)


class Progress(WorkerLesson, Base):
    __tablename__ = "learning_progress"
    __table_args__ = (UniqueConstraint("worker_id", "lesson_id"),)
    id = Column(Integer, primary_key=True)
    revision = Column(Integer, nullable=False)
    seconds = Column(Integer, default=0, nullable=False)
    watched = Column(Boolean, default=False, nullable=False)


class Attempt(WorkerLesson, Base):
    __tablename__ = "learning_attempts"
    __table_args__ = (Index("ix_learning_history", "worker_id", "lesson_id"),
                      CheckConstraint("score BETWEEN 0 AND 5"))
    id = Column(Integer, primary_key=True)
    revision = Column(Integer, nullable=False)
    answers = Column(JSON, nullable=False)
    score = Column(Integer, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class Certificate(WorkerLesson, Base):
    __tablename__ = "learning_certificates"
    __table_args__ = (UniqueConstraint("worker_id", "lesson_id"),
                      CheckConstraint("score BETWEEN 3 AND 5"))
    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    attempt_id = Column(Integer, ForeignKey("learning_attempts.id"), unique=True, nullable=False)
    name = Column(String(255), nullable=False)
    title = Column(String(160), nullable=False)
    skill = Column(String(100), nullable=False)
    score = Column(Integer, nullable=False)
    issued = Column(DateTime, default=datetime.utcnow, nullable=False)


class Reward(WorkerLesson, Base):
    __tablename__ = "learning_rewards"
    __table_args__ = (UniqueConstraint("worker_id", "lesson_id", "milestone"),)
    id = Column(Integer, primary_key=True)
    milestone = Column(String(40), nullable=False)
    coins = Column(Integer, nullable=False)
    earned = Column(DateTime, nullable=False)


class Centre(Base):
    __tablename__ = "assessment_locations"
    __table_args__ = (UniqueConstraint("name", "address"),)
    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    address = Column(String(300), nullable=False)


class Slot(Base):
    __tablename__ = "assessment_slots"
    __table_args__ = (UniqueConstraint("location_id", "profession", "skill", "starts"),
                      CheckConstraint("capacity > 0 AND reserved BETWEEN 0 AND capacity"))
    id = Column(Integer, primary_key=True)
    location_id = Column(Integer, ForeignKey("assessment_locations.id"), nullable=False)
    location = relationship(Centre)
    profession = Column(String(50), nullable=False)
    skill = Column(String(100), nullable=False)
    starts = Column(DateTime, nullable=False, index=True)
    capacity = Column(Integer, nullable=False)
    reserved = Column(Integer, default=0, nullable=False)


class Assessment(Base):
    __tablename__ = "assessment_bookings"
    id = Column(Integer, primary_key=True)
    worker_id = Column(Integer, ForeignKey("workers.id"), nullable=False, index=True)
    slot_id = Column(Integer, ForeignKey("assessment_slots.id"), nullable=False, index=True)
    slot = relationship(Slot)
    worker = relationship("Worker")
    created = Column(DateTime, default=datetime.utcnow, nullable=False)
    confirmed = Column(DateTime)
    cancelled = Column(DateTime)
    passed = Column(Boolean)
    remarks = Column(String(1000))
    published = Column(DateTime)
    __table_args__ = (Index("uq_active_assessment", worker_id, slot_id, unique=True,
                            postgresql_where=cancelled.is_(None), sqlite_where=cancelled.is_(None)),
                      CheckConstraint("published IS NULL OR (passed IS NOT NULL AND confirmed IS NOT NULL AND cancelled IS NULL)"))

