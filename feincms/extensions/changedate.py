# ------------------------------------------------------------------------
# ------------------------------------------------------------------------
"""
Track the modification date for objects.
"""

from email.utils import mktime_tz, parsedate_tz

from django.db import models
from django.db.models.signals import pre_save
from django.utils import timezone
from django.utils.http import http_date
from django.utils.translation import gettext_lazy as _

from feincms import extensions


# ------------------------------------------------------------------------
def pre_save_handler(sender, instance, **kwargs):
    """
    Intercept attempts to save and insert the current date and time into
    creation and modification date fields.
    """
    now = timezone.now()
    if instance.id is None:
        instance.creation_date = now
    instance.modification_date = now


# ------------------------------------------------------------------------
def dt_to_utc_timestamp(dt):
    return int(dt.timestamp())


class Extension(extensions.Extension):
    def handle_model(self):
        self.model.add_to_class(
            "creation_date",
            models.DateTimeField(_("creation date"), null=True, editable=False),
        )
        self.model.add_to_class(
            "modification_date",
            models.DateTimeField(_("modification date"), null=True, editable=False),
        )

        self.model.last_modified = lambda p, request=None: p.modification_date

        pre_save.connect(pre_save_handler, sender=self.model)


# ------------------------------------------------------------------------
def last_modified_response_processor(page, request, response):
    # Don't include Last-Modified if we don't want to be cached
    if "no-cache" in response.get("Cache-Control", ""):
        return

    last_modified = page.last_modified()
    if last_modified is None:
        return

    # If we already have a Last-Modified, take the later one
    last_modified = dt_to_utc_timestamp(last_modified)
    if response.has_header("Last-Modified"):
        last_modified = max(
            last_modified, mktime_tz(parsedate_tz(response["Last-Modified"]))
        )

    response["Last-Modified"] = http_date(last_modified)


# ------------------------------------------------------------------------
