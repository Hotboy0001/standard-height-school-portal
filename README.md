# Standard Height International Schools

## Student daily attendance

After `seed_school` and `seed_operations`, run `python manage.py seed_attendance`
to create fictional class teacher assignments and a sample register. Open
**Student attendance** from the portal. Class teachers mark their assigned
sections. Academic administrators manage assignments and holidays in School
setup and review excuse requests.

The register covers weekdays excluding school holidays. Late arrivals start at
8:00 a.m. in Nigerian time. Excuse requests remain Pending until an academic
administrator approves them. Rejection keeps the request Pending for further
review. Corrections require a reason and retain a change history. Students can
view their own attendance history.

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

## Parent portal and academic planning

After the existing demo school and operations seeds, run:

```powershell
python manage.py migrate
python manage.py seed_learning
python manage.py test portal
```

The local credentials file contains `parent.demo` and `guardian.demo`. Both
have a verified link to one sample student, and `parent.demo` has a second
child. Change the temporary password on first sign in. The seed also adds
published weekly schemes and a timetable draft. It uses fictional records.

- Sign in as `registrar.demo` and open **Guardian accounts** to create an
  account after in-person verification, link or revoke children, or reset a
  password. Temporary credentials are shown once. Each guardian has a separate
  account.
- Open a child from the parent dashboard to view published reports, fees,
  attendance, schemes and the daily or weekly timetable. A report hold applies
  to the same term for both the student and guardian.
- Sign in as `academic.demo` to manage weekly schemes and timetables. Create
  periods and teacher availability in School setup. Set each offering's
  required weekly lessons on its setup record. Teachers with no availability
  entries are treated as available in every period.
- Timetable generation produces a draft using class and teacher constraints.
  Edit lessons manually, review conflicts and unplaced lessons, then publish.
  Publication replaces the term's live timetable. A complete draft is
  required. The generator uses a bounded search and may leave lessons
  unplaced even when another arrangement exists. Room conflicts are checked
  for manually entered rooms. Published versions are retained.
- Academic admins publish each weekly scheme. Saving edits as a draft keeps
  the last published content visible. Assigned teachers update weekly progress
  from the academic workspace.

The existing seed's legacy timetable remains visible until an academic admin
publishes a replacement. Use sample data locally until the deployment checks
above are complete.

## School announcements

Run `python manage.py seed_announcements` after the fictional school seeds to
add a school notice, an urgent SS1 Science notice and a teacher submission.
Open **Announcements** from the portal navigation. Teachers can submit notices
for assigned classes and subjects. The Principal, school administrators and
Super Admins can approve and publish. A published edit stays private until its
new revision is approved. Urgent notices are pinned through their expiry date.
The active feed uses current class assignments and verified guardian links.

External delivery is disabled by default. The portal works without it. The
delivery command defaults to a dry run:

```powershell
python manage.py send_announcements
```

Registrar staff can record verified contact details and consent in **School
setup → Announcement contacts**. Never put confidential student information in
announcement text. Email carries the notice and a portal link. WhatsApp uses
an approved template with two body parameters, the title and a short excerpt.

Before enabling a delivery worker, configure a public HTTPS
`ANNOUNCEMENT_SITE_URL` and verify the school's consent process and delivery
costs. Email requires `EMAIL_HOST`, `DEFAULT_FROM_EMAIL`, any required SMTP
credentials, and explicit `ANNOUNCEMENT_EMAIL_ENABLED=1` and
`ANNOUNCEMENT_EMAIL_ZERO_COST_VERIFIED=1`.

WhatsApp requires the official Cloud API, an approved template and a verified
zero-cost destination market. Configure the phone ID, token, API version,
template and language through the `ANNOUNCEMENT_WHATSAPP_*` environment
variables in `school/settings.py`. Set the verified template, country prefix
and verification expiry only after checking the exact template and market.
The worker refuses unverified or expired configurations. Pricing can change,
so leave sending disabled if zero cost cannot be confirmed.

After school approval, run `python manage.py send_announcements --send`
periodically using the existing server scheduler. No scheduler or external
service is enabled by this project. The worker rechecks consent and audience
before sending. A send interrupted after provider acceptance may be marked
uncertain or remain in progress; review those records before any manual retry.

## Professional report cards

The portal supports A4 portrait PDF downloads with the supplied school logo,
Class Teacher and Principal comments, signature images, signing dates and a
term attendance summary. PDFs are generated on demand from the published
snapshot. Existing published reports retain their original content.

For a local demonstration, after running the fictional school and attendance
seeds, run:

```powershell
python manage.py migrate
python manage.py seed_report_presentation
```

This adds clearly marked demo signature images for `teacher.ada` and
`principal.demo` and sets a sample start date if the demo term has none. It
does not sign or publish reports. Use the credentials in
`local/demo-logins.json` to sign in.

1. As `teacher.ada`, open **Class report sign-offs** and enter a comment
   for each SS1 Science student you want to publish.
2. As `principal.demo`, open the class review from the dashboard and add a
   final remark for each signed report. Select the reports to publish, or
   publish the whole class once all remaining reports are ready.
3. Sign in as the student or a verified guardian to view and download the
   report. Authorized academic staff and the assigned Class Teacher can also
   download published reports.

For real setup, set the term start date in School setup and record school
holidays. Teachers and the Principal can upload their own signature images.
The registrar can upload on their behalf after verifying identity, and can
replace the logo under **Report signatures and branding**. Only PNG and JPEG
images under 2 MB are accepted. Signature images are stored privately.

Attendance covers weekdays from the term start through publication, excluding
school holidays. Pending and unrecorded days are shown separately. Changes
to marks invalidate teacher sign-offs. Corrections require a reason, a fresh
sign-off and Principal approval. Earlier versions remain stored for audit.
Active term fee holds block student and guardian viewing and PDF downloads
until an authorized administrator manually releases the hold.

## Admission applications

Run migrations, then open **Admissions settings** from the portal as a
registrar or Super Admin. Add a class and term intake and open it for
applications. A Super Admin can grant or revoke admissions review access and
set the rejected application retention period.

For the local fictional demo, run:

```powershell
python manage.py migrate
python manage.py seed_admissions
```

Open **Admissions → Apply for admission** as a parent. Save the reference
and private code shown after submission. Use **Check application** to return
to the application. Sign in as `academic.demo` to review, request changes,
approve or reject. Sign in as `registrar.demo` to verify an approved
application and register the student. Demo passwords are in
`local/demo-logins.json`. The registrar can also submit an assisted
application and reset a lost application code after verifying identity.

Registration creates an enrollment and a short lived, single use activation
code. The registrar gives it to the verified family for the activation page.
Approval alone creates no student account. Guardian portal accounts are
linked separately after the existing in person verification process.

Photos are validated, stripped of metadata and stored privately in SQLite.
Use sample data until HTTPS, secure backups and the deployment privacy
checks are in place. Configure the retention period before using real
applicant data. A Super Admin can permanently delete eligible rejected
applications and their photos from settings. This does not remove copies
from existing backups, which require their own retention procedure.
Configure the web server’s request size limit to match the 2 MB photo limit
plus form overhead. No external messaging service is required.

## Teacher remarks

Set each term’s start and end dates in School setup. Weekly remarks use school
weeks in Nigerian local time, excluding weekends and recorded school holidays.
For the fictional local demo, `python manage.py seed_report_presentation`
sets missing dates for the demo term.

Teachers open **Teacher remarks** and choose a Class Teacher or subject
assignment. They can save weekly drafts and publish on the last school day
of the week or later. Late publication and corrections require a reason.
Students and verified parents see only the latest published weekly version.

Subject teachers also write a fresh **Final term remark** for each student.
The Class Teacher writes the overall remark through **Class report sign-offs**.
The Principal must review all required subject remarks and the Class Teacher
and Principal comments before publishing. Approved remarks are frozen into
the web report and PDF. Corrections require a reason and the existing
Principal approval workflow. Earlier published reports retain their content.

## Class Teacher conduct

Open **Class report sign-offs → Conduct** for an assigned student. The Class
Teacher records punctuality, discipline, respect, participation, teamwork and
responsibility on a 1–5 scale, plus a conduct comment. All six ratings and the
comment are required for Principal publication. They appear on the web report
and A4 PDF for authorized viewers, subject to the existing term fee hold.

After publication, the assigned Class Teacher can republish conduct alone
with a reason. The previous snapshot and correction history remain stored.
Academic marks, other remarks and the original Principal approval are
unchanged. Academic corrections still require Principal approval.

For the existing fictional SS1 Science demo, run
`python manage.py seed_conduct` to add draft conduct where no report or draft
exists. Existing published reports remain unchanged.

## School calendar

Run migrations, then open **School calendar** in the portal. The Principal and
academic administrators can publish events, exams and holidays, edit entries,
cancel them and inspect revision history. Exam clashes require acknowledgement.
Holiday changes affecting recorded attendance require a preview and confirmation.
Existing holiday dates are imported during migration.

The public calendar shows public school events and holidays. Class entries
require an authorized portal account. Calendar notifications appear in the
portal. Verified parents and staff can opt in to email and WhatsApp under
**Calendar → Notifications → Notification preferences**. External messages are
queued only. No delivery service is enabled by this feature.

For fictional examples, run `python manage.py seed_calendar` after preparing
the existing school demo. It creates a public event, a class exam and a holiday.

## Homework and assignments

Assigned subject teachers open **Homework → Create homework** for a subject.
Students can submit text and up to five JPG, PNG, PDF or DOCX files totaling
5 MB. Late submissions are labeled. Teachers can open another attempt, publish
grades and feedback, or correct a published grade with a reason.

Teachers confirm missing work as zero. The latest graded attempt counts toward
the Note calculation. Pending work blocks confirmation. The proposed Note is
10 times earned marks divided by available marks, rounded to the nearest half
mark. The assigned teacher confirms it into draft term marks. Published reports
still require Principal approval for corrections.

Verified parents see their children's homework status and published results.
Attachments are available to the student and assigned teachers. Notifications
appear in the portal, with deadline reminders available 24 hours before the
deadline. No external delivery is enabled.

After migrations, run `python manage.py seed_homework` for fictional SS1 Science
examples. The command skips classes with published reports.

## Student profiles

After running migrations, sign in as the registrar or a school administrator
and open **Student profiles**. Search by name or registration number. Create or
update a profile, add guardian details, and enter the primary and backup
emergency contacts. Record which guardian authorized each contact.

For registered admission applicants, **Review admission details for import**
lets the registrar verify and copy the photo and guardian details. Complete the
relationship and address in person. Importing details never grants a parent
account access. Use **Guardian accounts** to verify and manage those links.

Students see their own photo. Verified parents see their children's photos,
their own linked guardian details and emergency contacts. Assigned class
teachers can see emergency contacts; subject teachers can view photos within
their current assignments. Profile changes require the registrar or a school
administrator. Photos are validated and stored in the private database, with
permission checks on every photo request.

Run `python manage.py test portal.test_profiles` to check profile permissions,
photo validation, admission import and contact management. Use fictional data
until HTTPS, access controls and a tested off-instance backup are in place.

## Fee receipts

After migrations, open **Finance workspace** and record a payment with its
method and optional reference. The portal issues a numbered receipt and saves
the balance immediately after the payment. Repeated submissions of the same
form do not create a second payment.

Use **Manage receipts and past payments** to find older payments. Finance
Administrators and Super Admins can verify the date and historical balance to
issue a receipt, or void and replace an existing receipt with a reason.
Changing an amount requires confirmation and records the old and new ledger
values. Existing receipt copies retain their original details and show VOID.

Students and verified parents can open their permitted receipts from the fee
account. Each receipt offers A4 browser printing and PDF downloads in A4 or
80 mm format. Receipt access is checked for each request.

Run `python manage.py test portal.test_receipts` to verify issuance, balances,
corrections, access and PDF generation.

## Biodata dashboard

Run migrations, then open **Biodata dashboard** in the portal. The Registrar
manages student biodata. Super Admins manage staff biodata for existing staff
accounts. The Principal sees schoolwide summaries. Teachers see limited
profiles for their current assignments, and families see their permitted records.

The dashboard shows counts by class, student gender and staff department, plus
profile completeness. Individual PDF and Excel exports are restricted to the
respective managers. The Principal can export summaries. Downloads and profile
changes are audited.

Students, verified parents and staff can request corrections. Reviewers see
the proposed changes before approval. For guardian or emergency changes
entered as office notes, the reviewer must update the relevant profile screens
and confirm that work. Approval is blocked if access is revoked or the profile
has changed since submission.

Run `python manage.py test portal.test_biodata` for permission, export,
completeness and approval tests. Use fictional records until the deployment
privacy and backup checks are complete.


## Production deployment

See [the production deployment and data review checklist](docs/production.md) before using real student records.


### Sign-in artwork

`static/campus-architecture.webp` is a WebP conversion of *Hezekiah Oluwasanmi Library at OAU* by Eminence190, released under CC0. The photograph is credited on the sign-in page and depicts Obafemi Awolowo University. `static/school-crest.webp` is a small rendition of the existing school logo in `assets/standard-height-logo.jpg`.

- [Original photograph and license](https://commons.wikimedia.org/wiki/File:Hezekiah_Oluwasanmi_Library_at_OAU.jpg)
