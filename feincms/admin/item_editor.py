# ------------------------------------------------------------------------
# ------------------------------------------------------------------------


import copy
import logging
import warnings

from content_editor.admin import ContentEditor, ContentEditorInline
from django import forms
from django.apps import apps
from django.contrib.admin.utils import unquote
from django.contrib.auth import get_permission_codename
from django.core import checks
from django.http import Http404
from django.utils.translation import gettext

from feincms.extensions import ExtensionModelAdmin
from feincms.signals import itemeditor_post_save_related


# ------------------------------------------------------------------------
# The content editor is shown before the content type inlines; this
# placeholder fieldset is removed from the fieldsets. It is kept so that
# fieldsets which still list it work.
FEINCMS_CONTENT_FIELDSET_NAME = "FEINCMS_CONTENT"
FEINCMS_CONTENT_FIELDSET = (FEINCMS_CONTENT_FIELDSET_NAME, {"fields": ()})

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------------
class ItemEditorForm(forms.ModelForm):
    """
    The item editor form contains hidden region and ordering fields and should
    be used for all content type inlines.
    """

    region = forms.CharField(widget=forms.HiddenInput())
    ordering = forms.IntegerField(widget=forms.HiddenInput())


# ------------------------------------------------------------------------
class FeinCMSInline(ContentEditorInline):
    """
    django-content-editor's ``ContentEditorInline`` used for content types.
    """

    form = ItemEditorForm
    template = "admin/feincms/content_inline.html"


# ------------------------------------------------------------------------
class ItemEditor(ExtensionModelAdmin, ContentEditor):
    """
    The ``ItemEditor`` is a drop-in replacement for ``ModelAdmin`` with the
    speciality of knowing how to work with :class:`feincms.models.Base`
    subclasses and associated content types. It uses django-content-editor's
    ``ContentEditor`` for editing the content.

    It does not have any public API except from everything inherited from'
    the standard ``ModelAdmin`` class.
    """

    def check(self, **kwargs):
        errors = super().check(**kwargs)
        if not apps.is_installed("content_editor"):
            errors.append(
                checks.Error(
                    '"content_editor" must be in INSTALLED_APPS.',
                    hint="The ItemEditor is built on django-content-editor"
                    " and needs its templates and static files.",
                    obj=self.__class__,
                    id="feincms.E001",
                )
            )
        return errors

    def get_inline_instances(self, request, *args, **kwargs):
        inline_instances = super().get_inline_instances(request, *args, **kwargs)
        self.append_feincms_inlines(inline_instances, request)
        return inline_instances

    def append_feincms_inlines(self, inline_instances, request):
        """
        Append generated FeinCMS content inlines to native django inlines.
        """
        for inline_class in self.get_feincms_inlines(self.model, request):
            inline_instance = inline_class(self.model, self.admin_site)
            inline_instances.append(inline_instance)

    def can_add_content(self, request, content_type):
        perm = ".".join(
            (
                content_type._meta.app_label,
                get_permission_codename("add", content_type._meta),
            )
        )
        return request.user.has_perm(perm)

    def get_feincms_inlines(self, model, request):
        """Generate genuine django inlines for registered content types."""
        model._needs_content_types()

        inlines = []
        for content_type in model._feincms_content_types:
            if not self.can_add_content(request, content_type):
                continue

            attrs = {"__module__": model.__module__, "model": content_type}

            if hasattr(content_type, "feincms_item_editor_inline"):
                inline = content_type.feincms_item_editor_inline
                attrs["form"] = inline.form

                if hasattr(content_type, "feincms_item_editor_form"):
                    warnings.warn(
                        f"feincms_item_editor_form on {content_type} is ignored because "
                        "feincms_item_editor_inline is set too",
                        RuntimeWarning,
                        stacklevel=2,
                    )

            else:
                inline = FeinCMSInline
                attrs["form"] = getattr(
                    content_type, "feincms_item_editor_form", inline.form
                )

            attrs["regions"] = {
                region.key
                for region in model._feincms_all_regions
                if content_type in region._content_types
            }
            if icon := getattr(content_type, "feincms_item_editor_icon", None):
                attrs["icon"] = icon

            name = f"{content_type.__name__}FeinCMSInline"
            # TODO: We generate a new class every time. Is that really wanted?
            inline_class = type(name, (inline,), attrs)
            inlines.append(inline_class)
        return inlines

    def get_content_type_map(self, request):
        """Prepare mapping of content types to their prettified names."""
        content_types = []
        for content_type in self.model._feincms_content_types:
            if self.model == content_type._feincms_content_class:
                content_name = content_type._meta.verbose_name
                content_types.append((content_name, content_type.__name__.lower()))
        return content_types

    def get_extra_context(self, request):
        """Return extra context parameters for add/change views."""

        extra_context = {
            "request": request,
            "model": self.model,
            "available_templates": getattr(self.model, "_feincms_templates", ()),
            "has_parent_attribute": hasattr(self.model, "parent"),
            "content_types": self.get_content_type_map(request),
            "feincms_item_editor": {
                "templateRegions": {
                    key: [region.key for region in template.regions]
                    for key, template in getattr(
                        self.model, "_feincms_templates", {}
                    ).items()
                },
                "messages": {
                    "changeTemplate": gettext(
                        "Really change template? All changes are saved."
                    ),
                    "changeTemplateWithMove": gettext(
                        "Really change template? All changes are saved and"
                        " content from %(source_regions)s is moved to"
                        " %(target_region)s."
                    ),
                },
            },
        }

        for processor in self.model.feincms_item_editor_context_processors:
            extra_context.update(processor(request))

        return extra_context

    def add_view(self, request, **kwargs):
        if not self.has_add_permission(request):
            logger.warning(
                'Denied adding %s to "%s" (no add permission)', self.model, request.user
            )
            raise Http404

        context = {}

        # insert dummy object as 'original' so template code can grab defaults
        # for template, etc.
        context["original"] = self.model()

        # If there are errors in the form, we need to preserve the object's
        # template as it was set when the user attempted to save it, so that
        # the same regions appear on screen. The POST may lack template_key
        # (field not in the form, incomplete request); keep the default then.
        if request.method == "POST" and hasattr(self.model, "_feincms_templates"):
            if template_key := request.POST.get("template_key"):
                context["original"].template_key = template_key

        context.update(self.get_extra_context(request))
        context.update(kwargs.get("extra_context", {}))
        kwargs["extra_context"] = context
        return super().add_view(request, **kwargs)

    def render_change_form(self, request, context, **kwargs):
        if kwargs.get("add"):
            if request.method == "GET" and "adminform" in context:
                # ensure that initially-selected template in form is also
                # used to render the initial regions in the item editor
                form = context["adminform"].form
                if "template_key" in form.initial:
                    form.instance.template_key = form.initial["template_key"]
                    context["original"].template_key = form.initial["template_key"]
        return super().render_change_form(request, context, **kwargs)

    def change_view(self, request, object_id, **kwargs):
        obj = self.get_object(request, unquote(object_id))
        if not self.has_change_permission(request, obj):
            logger.warning(
                'Denied editing %s to "%s" (no edit permission)',
                self.model,
                request.user,
            )
            raise Http404

        context = {}
        context.update(self.get_extra_context(request))
        context.update(kwargs.get("extra_context", {}))
        kwargs["extra_context"] = context
        return super().change_view(request, object_id, **kwargs)

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        itemeditor_post_save_related.send(
            sender=form.instance.__class__, instance=form.instance, created=not change
        )

    @property
    def change_form_template(self):
        opts = self.model._meta
        return [
            f"admin/feincms/{opts.app_label}/{opts.object_name.lower()}/item_editor.html",
            f"admin/feincms/{opts.app_label}/item_editor.html",
            "admin/feincms/item_editor.html",
        ]

    def get_fieldsets(self, request, obj=None):
        """
        Remove the FEINCMS_CONTENT_FIELDSET placeholder, the content editor
        is shown before the content type inlines.
        """
        fieldsets = [
            fieldset
            for fieldset in copy.deepcopy(super().get_fieldsets(request, obj))
            if fieldset[0] != FEINCMS_CONTENT_FIELDSET_NAME
        ]
        # Collapsed fieldsets (e.g. extension options) are shown as tabs
        for _name, options in fieldsets:
            options["classes"] = [
                "tabbed" if cls == "collapse" else cls
                for cls in options.get("classes", ())
            ]
        return fieldsets

    # These next are only used if later we use a subclass of this class
    # which also inherits from VersionAdmin.
    revision_form_template = "admin/feincms/revision_form.html"

    recover_form_template = "admin/feincms/recover_form.html"

    def _reversion_revisionform_view(
        self, request, version, template_name, extra_context=None
    ):
        context = extra_context or {}
        context.update(self.get_extra_context(request))
        return super()._reversion_revisionform_view(
            request, version, template_name, context
        )
