from django.db import migrations


def import_holidays(apps, schema_editor):
    Holiday = apps.get_model("portal", "SchoolHoliday")
    Entry = apps.get_model("portal", "CalendarEntry")
    Revision = apps.get_model("portal", "CalendarRevision")
    for holiday in Holiday.objects.filter(calendar_entry__isnull=True).iterator():
        entry = Entry.objects.create(kind="holiday", title=holiday.name, public=True,
            start_date=holiday.date, end_date=holiday.date)
        holiday.calendar_entry = entry
        holiday.save(update_fields=["calendar_entry"])
        Revision.objects.create(entry=entry, number=1, action="imported", data={
            "kind": "holiday", "title": holiday.name, "section": None, "term": None,
            "offering": None, "supervisor": None, "public": True, "start_date": str(holiday.date),
            "end_date": str(holiday.date), "start_time": None, "end_time": None,
            "venue": "", "description": "", "cancelled": False})


class Migration(migrations.Migration):
    dependencies = [("portal", "0015_calendarentry_schoolholiday_calendar_entry_and_more")]
    operations = [migrations.RunPython(import_holidays, migrations.RunPython.noop)]
