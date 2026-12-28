# ------------------------------------------------------------------------
# ------------------------------------------------------------------------


import logging
import re
from importlib import import_module

from django.apps import apps
from django.core.exceptions import ImproperlyConfigured
from django.db.models import AutoField, CharField

from feincms import settings


logger = logging.getLogger(__name__)


# ------------------------------------------------------------------------
def get_object(path, fail_silently=False):
    # Return early if path isn't a string (might already be an callable or
    # a class or whatever)
    if not isinstance(path, str):
        return path

    try:
        return import_module(path)
    except ImportError:
        try:
            dot = path.rindex(".")
            mod, fn = path[:dot], path[dot + 1 :]

            return getattr(import_module(mod), fn)
        except (AttributeError, ImportError):
            if not fail_silently:
                raise


# ------------------------------------------------------------------------
def get_model_instance(app_label, model_name, pk):
    """
    Find an object instance given an app_label, a model name and the
    object's pk.

    This is used for page's get_link_target but can be used for other
    content types that accept e.g. either an internal or external link.
    """

    try:
        model = apps.get_model(app_label, model_name)
    except LookupError:
        return None

    try:
        instance = model._default_manager.get(pk=pk)
        return instance
    except model.DoesNotExist:
        pass

    return None


# ------------------------------------------------------------------------
REDIRECT_TO_RE = re.compile(r"^(?P<app_label>\w+)\.(?P<model_name>\w+):(?P<pk>\d+)$")


def match_model_string(s):
    """
    Try to parse a string in format "app_label.model_name:pk", as is used
    Page.get_link_target()

    Returns a tuple app_label, model_name, pk or None if the string
    does not match the expected format.
    """

    match = REDIRECT_TO_RE.match(s)
    if not match:
        return None
    matches = match.groupdict()
    return (matches["app_label"], matches["model_name"], int(matches["pk"]))


# ------------------------------------------------------------------------
def copy_model_instance(obj, exclude=None):
    """
    Copy a model instance, excluding primary key and optionally a list
    of specified fields.
    """

    exclude = exclude or ()
    initial = {
        f.name: getattr(obj, f.name)
        for f in obj._meta.fields
        if not isinstance(f, AutoField)
        and f.name not in exclude
        and f not in obj._meta.parents.values()
    }
    return obj.__class__(**initial)


# ------------------------------------------------------------------------
def shorten_string(str, max_length=50, ellipsis=" … "):
    """
    Shorten a string for display, truncate it intelligently when too long.
    Try to cut it in 2/3 + ellipsis + 1/3 of the original title. Also try to
    cut the first part off at a white space boundary instead of in mid-word.
    """

    if len(str) <= max_length:
        return str
    if max_length <= len(ellipsis):
        # No room for the ellipsis and any of the string; a plain
        # truncation is the only result that honours max_length.
        # (Slicing with a negative tail length below would return
        # almost the whole string instead.)
        return str[:max_length] if max_length > 0 else ""
    first_part = int(max_length * 0.6)
    next_space = str[first_part : (max_length // 2 - first_part)].find(" ")
    if next_space >= 0 and first_part + next_space + len(ellipsis) < max_length:
        first_part += next_space
    tail_length = max_length - first_part - len(ellipsis)
    if tail_length <= 0:
        return str[: max_length - len(ellipsis)] + ellipsis
    return str[:first_part] + ellipsis + str[-tail_length:]


# ------------------------------------------------------------------------
def get_page_model():
    """
    Return the page model configured with ``FEINCMS_DEFAULT_PAGE_MODEL``.
    """

    return apps.get_model(*settings.FEINCMS_DEFAULT_PAGE_MODEL.split("."))


# ------------------------------------------------------------------------
def get_singleton(template_key, cls=None, raise_exception=True):
    cls = cls or settings.FEINCMS_DEFAULT_PAGE_MODEL
    try:
        model = apps.get_model(*cls.split("."))
        try:
            singleton = model._feincms_templates[template_key].singleton
        except AttributeError as e:
            raise ImproperlyConfigured(
                f"{model!r} does not seem to be a valid FeinCMS base class ({e!r})"
            )
        except KeyError:
            raise ImproperlyConfigured(
                f"{template_key!r} is not a registered template for {model!r}!"
            )
        if not singleton:
            raise ImproperlyConfigured(
                f"{template_key!r} is not a *singleton* template for {model!r}!"
            )
        # Raises DoesNotExist if the object hasn't been created yet, and
        # MultipleObjectsReturned if it isn't exactly a singleton
        return model._default_manager.get(template_key=template_key)
    except Exception:
        if raise_exception:
            raise
        logger.warning(
            "Could not load the singleton %r of %s", template_key, cls, exc_info=True
        )
        return None


def get_singleton_url(template_key, cls=None, raise_exception=True):
    obj = get_singleton(template_key, cls, raise_exception)
    return obj.get_absolute_url() if obj else "#broken-link"


class ChoicesCharField(CharField):
    """
    ``models.CharField`` with choices, which makes the migration framework
    always ignore changes to ``choices``, ever.
    """

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("choices", [("", "")])  # Non-empty choices for get_*_display
        super().__init__(*args, **kwargs)

    def deconstruct(self):
        name, _path, args, kwargs = super().deconstruct()
        kwargs["choices"] = [("", "")]
        return name, "django.db.models.CharField", args, kwargs
