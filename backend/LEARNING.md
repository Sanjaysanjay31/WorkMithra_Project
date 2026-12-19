# WorkMithra Skill Development

## Run and explore

Start the configured FastAPI server from the repository root in PowerShell.

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

In a second root terminal, run `npm ci` and `npm run web`. Set
`EXPO_PUBLIC_API_URL` to the matching backend if the project targets a deployed
server. Use the LAN address on a physical device.

Sign in as a worker. Open **Worker Profile → Skill Development**. The dashboard
and history show the authenticated account only. The catalog contains Electrician,
Plumber, Painter, Carpenter and Mechanic lessons. No test account is needed.

## Publish courses

1. Open [Course studio](http://localhost:8000/learning/studio) and sign in using an
   existing admin account in the users table. The browser keeps the token in
   memory. Admin read/write APIs enforce the server-issued role.
2. Choose **New course** or edit a lesson in the live library. Existing legacy
   demo records remain excluded from worker results. Copying a course into a
   live draft copies content only.
3. Set profession, skill level, skill, title, Telugu description, one to six objectives,
   HTTPS thumbnail and video URL, and duration in seconds. Use a YouTube
   watch link or direct HTTPS MP4, M4V, WebM or HLS media supported by your
   clients. Confirm content rights, Telugu audio, practical accuracy and playback
   before publication. URL validation checks format only.
4. Enter five distinct prompts, each with four different options. Choose one
   correct option per prompt. The REST API uses zero-based answer indexes.
5. Save unpublished for a draft. Check **Published to workers** and save to
   release. Clear it and save to withdraw. Editing increments the revision,
   resets resume position and rejects stale submissions. Historical attempts
   and the first passing certificate remain. Use a new ID for a different course.

## Source register

These external demonstrations are linked through the YouTube player. The
fixture uses the watch page’s duration and thumbnail. Titles, embed flags and
sample frames were checked, without downloading or redistributing the videos.

| Course | Source | Length |
|---|---|---|
| Advanced Pipe Fitting | [CPVC water line](https://www.youtube.com/watch?v=zvaicTCD-AE) | 14:48 |
| Detecting and Repairing Water Leaks | [Tap washer replacement](https://www.youtube.com/watch?v=E51uDGfmoM8) | 3:57 |
| Bathroom Plumbing Installation | [Wall mixer installation](https://www.youtube.com/watch?v=daUVpeKtYrU) | 10:20 |
| Tap and Valve Installation | [Water tap fittings](https://www.youtube.com/watch?v=aTmzpxhFv4w) | 5:58 |
| Water Tank Maintenance | [Tank plumbing connections](https://www.youtube.com/watch?v=l4BFxS_Vl48) | 11:59 |
| Basic Electrical Wiring | [Phase and neutral](https://www.youtube.com/watch?v=X1XnopPb-Ns) | 9:08 |
| Switchboard Installation | [Switchboard wiring](https://www.youtube.com/watch?v=c-U6Zq3YH-A) | 4:26 |
| Electrical Fault Detection | [Motor winding fault](https://www.youtube.com/watch?v=K6vb9yLq5Oo) | 14:32 |
| Fan Installation and Repair | [Ceiling fan assembly](https://www.youtube.com/watch?v=picn9h27oP4) | 5:29 |
| Electrical Safety Practices | [RCCB demonstration](https://www.youtube.com/watch?v=BoJebw35FLc) | 10:43 |
| Choosing Rollers and Brushes | [House Construction Telugu](https://www.youtube.com/watch?v=6-NEcPEdMH8) | 6:43 |
| Wooden Door Fitting | [Door hardware and fitting](https://www.youtube.com/watch?v=-Guh6PCUJq4) | 16:03 |
| Motorcycle Engine Oil Service | [Bike servicing in Telugu](https://www.youtube.com/watch?v=J7Ggs2Bqu4Q) | 15:28 |

Electrical demonstrations are observational. Do not reproduce live tests.
See [OSHA electrical work practices](https://www.osha.gov/enforcement/directives/std-01-16-007)
for background on isolation and qualification. A course certificate records quiz
completion only.

## Persistence and analytics

Startup registers the SQLAlchemy tables with `create_all` and adds the
`level` column to `learning_course_info` on older databases. It imports missing
course content without inserting any progress, worker accounts or bookings.
Existing course edits and publication decisions are preserved.
`learning_rewards` grants 20 coins for a passing attempt and an additional 10
for a perfect quiz. Each milestone is unique per account and lesson. Rewards
are non-cash. Historical qualifying attempts are included, excluding old demos.

`GET /learning/me` returns personal courses, achievements and certificates.
`PUT /learning/lessons/{id}/progress` saves playback. The optional
`POST /learning/lessons/{id}/attempts` quiz needs three of five answers for
a certificate. The first pass fixes the certificate score and issue date.

Startup adds the nullable JSON column `learning_questions.translations` and fills
matching catalog questions. Use Course Studio to translate custom questions.
Keep all four choices in the same order across languages. The server grades
one set of indexes and returns explanations only after submission.

`GET /learning/demand?days=90&city=Kakinada&trade=Electrician` returns real
aggregates. Supply optional `area` and `skill` from the response filters. Only the Demand
page offers a separate preview via `sample=true` when local coverage is sparse.
No preview data enters recommendations or worker records.

Live demand uses non-cancelled booking requests over 7, 30 or 90 days.
Missing service and location fields can fall back to the booked worker’s
primary skill and profile areas. Groups require three distinct customers.
Map points represent public landmarks or city centers from `services/demand_places.py`.
They approximate service areas and never identify a customer address.
Accepted bookings are a subset of requests. Price averages require settled
prices from at least three customers.
The dashboard recommends a skill only within the signed-in worker's area and
professions, derived from their profile and linked services. A general trade
request alone cannot establish demand for a specific course. Medium starts at
five requests over 90 days and high at ten. Listed skills, services and earned
certificates are excluded. A worker can still see demand for a skill without
a matching published lesson. The dashboard explains missing profile fields,
limited demand and skills already covered. Simulated zones come from separate fixtures and never
enter the live aggregate. When live coordinates are unavailable, select **Explore separate demo map**.

## Focused checks

```powershell
backend\.venv\Scripts\python.exe -m pytest backend/tests/test_learning.py -q
npm test -- --runInBand --watchAll=false worker_learning.test.tsx worker_profile.test.tsx
npx tsc --noEmit
npx expo export --platform web
```
