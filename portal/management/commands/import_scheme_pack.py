import hashlib
import json
from pathlib import Path

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from portal.models import SchemeReference


class Command(BaseCommand):
    help = "Import a privately prepared scheme pack as unassigned references."

    def add_arguments(self, parser):
        parser.add_argument("directory", type=Path)
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        directory = options["directory"].resolve()
        try:
            rows = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
            if not isinstance(rows, list) or not rows:
                raise ValueError("Manifest must contain a nonempty list.")
            prepared = []
            seen = set()
            for row in rows:
                level, subject, term = row["level"], row["subject"], row["term"]
                start, end = row["start_page"], row["end_page"]
                filename = row["file"]
                path = (directory / filename).resolve()
                if path.parent != directory or path.suffix.lower() != ".pdf":
                    raise ValueError("PDF files must be directly inside the pack directory.")
                if (level not in {"JSS1", "JSS2", "JSS3", "SS1", "SS2", "SS3"} or
                        not isinstance(subject, str) or not 1 <= len(subject) <= 150 or
                        type(term) is not int or term not in (1, 2, 3) or
                        type(start) is not int or type(end) is not int or not 1 <= start <= end):
                    raise ValueError("Invalid level, subject, term or page range.")
                if path.stat().st_size > 5 * 1024 * 1024:
                    raise ValueError(f"{filename} exceeds 5 MB.")
                data = path.read_bytes()
                digest = hashlib.sha256(data).hexdigest()
                if not data.startswith(b"%PDF-") or digest != row["sha256"] or digest in seen:
                    raise ValueError(f"Invalid or duplicate PDF: {filename}")
                seen.add(digest)
                prepared.append((level, subject, term, start, end, path, digest))
        except (OSError, KeyError, TypeError, ValueError) as exc:
            raise CommandError(str(exc)) from exc

        if options["dry_run"]:
            self.stdout.write(f"Validated {len(prepared)} references. Nothing imported.")
            return
        created = 0
        with transaction.atomic():
            for level, subject, term, start, end, path, digest in prepared:
                if SchemeReference.objects.filter(sha256=digest).exists():
                    continue
                reference = SchemeReference(level=level, subject=subject, term_number=term,
                                            start_page=start, end_page=end, sha256=digest)
                reference.file.save(path.name, ContentFile(path.read_bytes()), save=True)
                created += 1
        self.stdout.write(f"Imported {created} references. Existing references were left unchanged.")
