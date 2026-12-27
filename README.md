# Standard Height International Schools

## School coverage

Run `python manage.py seed_school` after migrations to create fictional sections for P4–P6, JSS1–JSS3 and SS1–SS3. The existing SS1 Science and Arts sections remain available. The sample sections use Mathematics, English and Basic Science as illustrative subjects. Configure the school’s actual subjects, streams and assignments in School setup.

Every section uses Test /30, Note /10 and Exam /60, half marks, equal subject weights, the A–F cutoffs described below, and Principal approval. Teachers open assigned rosters to enter marks. The Principal opens each section under Principal review. Student reports remain private to the student.

The seed preserves existing scores and passwords. Newly generated credentials are in `local/demo-logins.json`. Run `python manage.py seed_operations` for fictional fee and academic operations examples.

## SS1 Science report-card pilot

After migrating, run `.\.venv\Scripts\python manage.py seed_pilot` from the project directory. This extends the fictional school to 35 SS1 Science students and creates the Principal account. Its initial password is in `local/demo-logins.json`.

1. Sign in as `teacher.ada`, open SS1 Science Mathematics, and choose **Enter or upload marks**. Other pilot subjects are assigned to `teacher.tomi`.
2. Edit a student’s marks or upload a UTF-8 CSV with the header `registration,test,note,exam,reason`. Preview and confirm the import. Leave missing marks blank. Whole and half marks are accepted.
3. Sign in as `principal.demo`, open SS1 Science under Principal review, inspect the draft and select **Approve and publish**.
4. Sign in as a student to open their published report. A missing required mark makes the report incomplete. Positions that depend on missing marks remain pending.
5. To correct a published mark, the assigned teacher enters the new mark and a reason. The Principal reviews and publishes the new version. Earlier snapshots and mark changes remain stored.

The pilot uses Test /30, Note /10 and Exam /60. Grade cutoffs are A 70, B 60, C 50, D 40 and F below 40. Subjects count equally. The displayed average has one decimal place. Ranking uses exact averages and shared positions with gaps. One missing mark can keep positions pending for the entire class until the subject is complete.

Run `python manage.py test portal` for the foundation and report tests. The pilot uses fictional records locally. Daily operations are described below.

A local foundation for the public school site and portal. The four public pages, authentication, registration, term setup, enrollment, teacher assignments, dashboards and roster filtering are implemented. Report cards and daily operations are available in the portal.

## Run the fictional school

Use Python 3.12 and run these PowerShell commands from this directory. Compiled CSS and HTMX are included. Node.js is needed only when rebuilding frontend assets.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python manage.py migrate
.\.venv\Scripts\python manage.py seed_demo
.\.venv\Scripts\python manage.py runserver 127.0.0.1:8765 --insecure
```

Open [the local site](http://127.0.0.1:8765/). The development server's `--insecure` flag serves local static files while Django debug mode is off. Bind it to loopback for this fictional-data milestone. On Linux, use the same management commands with `.venv/bin/python`.

The seed creates two individual Super Admins, one registrar, two teachers, four students, two classes, two subjects and one current term. Read the generated passwords in `local/demo-logins.json` on this computer. The file contains initial credentials for the fictional walkthrough only. Reseeding preserves existing passwords and enrollments. If you reset a password, use the newly chosen password. The local database, secret and credentials belong to this machine and are excluded from the source archive.

## Try the milestone

1. Sign in as `registrar.demo`. Open **School setup → Accounts → Add account**. Register a fictional student with an entry class and term. Copy their issued registration number. The login number keeps its original class, stream and suffix when the student's enrollment changes.
2. From **Dashboard → Account access**, choose the new student and issue a single-use code after the in-person identity check. The code expires after 15 minutes. Another issuance replaces it.
3. Have the student open **Activate an account or use a reset code** in a separate private browser session. On a shared device, sign out of the registrar account before handing it over. The student enters their identifier, code and private password, then signs in to see their own enrollment.
4. Sign in as `teacher.ada` and open the SS1 Science Mathematics roster. Filter by a name or registration number. Submitting the filter updates the results with HTMX. The same GET form returns a complete page with JavaScript disabled. This foundation assumes everyone in a class takes the subjects offered to that class.
5. Use **School setup** to manage sections, subjects, terms, enrollments and teacher assignments. For promotion, make the old term noncurrent, create the next current term, then add the new term's enrollment and offerings. Historical enrollments remain in the database.
6. Sign in as `primary.demo` or `backup.demo` to issue a teacher or ordinary administrator's recovery code, or open **Staff permissions** to grant or revoke an administrative role. The Super Admin accounts are individual Django superusers. A registrar can issue student codes and use school setup. The ordinary school administrator dashboard is a foundation for later workflows.
7. Inspect **School setup → Audit events** as a Super Admin. Code issuance, redemption, account registration, deactivation, reactivation and role changes identify the actor and account. The log excludes passwords and codes.

## Design handoff

Public templates live in `templates/public/`. Portal templates live in `templates/portal/`. Both use `templates/base.html` and components in `templates/partials/`. Edit shared colors, typography and spacing in `assets/site.css`. The provisional homepage illustration uses CSS and system fonts, so it needs no image or font downloads. Replace provisional admissions and contact copy with school-approved details before launch.

To rebuild with the pinned Node dependencies:

```powershell
npm.cmd ci
npm.cmd run build
```

The build writes `static/site.css` and the local HTMX distribution and license. The public pages load no JavaScript. The roster alone loads HTMX.

## Verification

```powershell
.\.venv\Scripts\python manage.py check
.\.venv\Scripts\python manage.py test portal
.\.venv\Scripts\python manage.py makemigrations --check --dry-run
```

Tests use a temporary database. They exercise teacher scope for full pages and fragments, student isolation, forged form choices, registration and promotion, code expiry and reuse, staff recovery, auditable grants and revocations, login throttling and CSRF handling.

## Deployment boundary

Use fictional records on loopback. Before using real records, verify HTTPS, host and proxy settings, secure cookies, server-side access controls, audit history and an encrypted off-instance restore. Confirm AWS coverage and run the release-day load test before school-wide rollout. The local server has no production TLS or backup scheduler and uses no AWS resources.


## Daily operations

After `seed_school`, run `python manage.py seed_operations`. Demo credentials for
`finance.demo`, `academic.demo` and `operations.demo` are in the local credentials file.
The seed adds SS1 Science fee entries, a timetable and sample syllabus PDFs.

- Finance staff record charges, payments and signed adjustments in naira. Set the
  standard deadline on the term in School setup. An individual extension changes
  the deadline immediately. An overdue positive balance permits a term hold.
  Finance staff manually release holds after verification.
- Academic staff use School setup to publish PDFs and manage timetable slots.
  Teachers record weekly progress for assigned offerings. Enrolled students can
  read the official syllabus and progress updates.
- Teachers confirm one check-in per day. The server uses Africa/Lagos time and
  marks arrivals from 8:00 a.m. late. Operations staff see the daily arrival list.
- Students can print a published report using the browser print dialog.

All examples use fictional data. Production still requires HTTPS, deployment
security, backup restoration and load testing.
