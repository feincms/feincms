import os
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from feincms.module.medialibrary.models import MediaFile


class Command(BaseCommand):
    help = "Prints all orphaned files in the `media/medialibrary` folder"

    def handle(self, **options):
        mediafiles = set(MediaFile.objects.values_list("file", flat=True))

        medialib_path = os.path.join(settings.MEDIA_ROOT, "medialibrary")

        for base, _dirs, files in os.walk(medialib_path):
            for f in files:
                # Storage names always use "/"
                full = Path(
                    os.path.relpath(os.path.join(base, f), settings.MEDIA_ROOT)
                ).as_posix()
                if full not in mediafiles:
                    self.stdout.write(full)
