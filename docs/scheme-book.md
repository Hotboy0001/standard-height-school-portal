# Scheme book review and student profiles

The scheme pack is private school material. Do not commit the original PDF, the
prepared pack or the database to Git. The importer creates unassigned references
only. Publishing a reference requires an academic administrator to review its
pages and select the exact existing offering. The school must verify the subject
and term because a term's name does not encode its ordinal number.

## Prepare and import

On a trusted computer, install PyMuPDF in a separate environment or the local
development environment. It is only required for preparing the pack, not for
running the portal.

    python -m pip install pymupdf
    python tools/prepare_scheme_pack.py "path/to/scheme.pdf" local/scheme-pack
    python manage.py import_scheme_pack local/scheme-pack --dry-run
    python manage.py migrate
    python manage.py import_scheme_pack local/scheme-pack

The destination must be a new directory. Preparation splits on detected page
headings and preserves the original pages. Check each extract before publishing,
especially where a heading or table continues across pages. The preparation
tool stops at the lesson-note appendix and skips duplicate subject/term headings.
It does not infer weekly objectives, activities, assessment rules or timetables.
The importer verifies hashes and skips previously imported files.

## Review and publish

Open **Academics → Review scheme book** as an academic administrator or Super
Admin. Filter by level or subject, open the PDF, and match it to an existing
class/subject/term offering. Check the confirmation and publish. Existing
published syllabuses are never replaced by this workflow. Students and verified
parents see only material associated with their enrolled class and term.

The supplied book covers JSS1–SS3. Primary 4–6 material is still needed.
Elective subjects and streams must be confirmed by the school. Timetables remain
separate and can be entered after the school supplies them.

## Server deployment

Back up the server database and private files before migration. Deploy the code,
transfer the prepared pack securely to a private server directory, and run the
dry run and import using the server's production environment. The pack is
excluded from Git, so a Git pull alone will not transfer it. Keep the pack and
private media outside Nginx's public static directory. Confirm billing coverage
before transferring data to AWS.
