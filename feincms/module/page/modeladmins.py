# ------------------------------------------------------------------------
# ------------------------------------------------------------------------


from functools import partial
from threading import local

from django.conf import settings as django_settings
from django.contrib import admin, messages
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponseRedirect
from django.templatetags.static import static
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from feincms import settings
from feincms.admin import item_editor, tree_editor

# ------------------------------------------------------------------------
from .forms import PageAdminForm


_local = local()


# ------------------------------------------------------------------------
class PageAdmin(item_editor.ItemEditor, tree_editor.TreeEditor):
    class Media:
        css = {}
        js = []

    form = PageAdminForm

    fieldset_insertion_index = 2
    fieldsets = [
        (None, {"fields": [("title", "slug"), ("active", "in_navigation")]}),
        (
            _("Other options"),
            {
                "classes": ["collapse"],
                "fields": ["template_key", "parent", "override_url", "redirect_to"],
            },
        ),
        # <-- insertion point, extensions appear here, see insertion_index
        # above
        item_editor.FEINCMS_CONTENT_FIELDSET,
    ]
    readonly_fields = []
    list_display = [
        "short_title",
        "is_visible_admin",
        "in_navigation_toggle",
        "template",
    ]
    list_filter = ["active", "in_navigation", "template_key", "parent"]
    search_fields = ["title", "slug"]
    prepopulated_fields = {"slug": ("title",)}

    raw_id_fields = ["parent"]
    radio_fields = {"template_key": admin.HORIZONTAL}

    @classmethod
    def add_extension_options(cls, *f):
        if isinstance(f[-1], dict):  # called with a fieldset
            cls.fieldsets.insert(cls.fieldset_insertion_index, f)
            f[1]["classes"] = list(f[1].get("classes", []))
            f[1]["classes"].append("collapse")
        else:  # assume called with "other" fields
            cls.fieldsets[1][1]["fields"].extend(f)

    def __init__(self, model, admin_site):
        if len(model._feincms_templates) > 4 and "template_key" in self.radio_fields:
            del self.radio_fields["template_key"]

        super().__init__(model, admin_site)

    in_navigation_toggle = tree_editor.ajax_editable_boolean(
        "in_navigation", _("in navigation")
    )

    def get_readonly_fields(self, request, obj=None):
        readonly = tuple(super().get_readonly_fields(request, obj=obj))
        if not settings.FEINCMS_SINGLETON_TEMPLATE_CHANGE_ALLOWED:
            if obj and obj.template and obj.template.singleton:
                readonly += ("template_key",)
        # A symlink publishes the content of another page, whatever its state
        # or site: only users who may change pages may set one.
        if hasattr(self.model, "symlinked_page") and not self.has_change_permission(
            request
        ):
            readonly += ("symlinked_page",)
        return readonly

    def get_form(self, request, *args, **kwargs):
        form = super().get_form(request, *args, **kwargs)
        return partial(form, modeladmin=self, request=request)

    def _actions_column(self, page):
        addable = getattr(page, "feincms_addable", True)

        preview_url = (
            f"../../r/{ContentType.objects.get_for_model(self.model).id}/{page.id}/"
        )
        actions = super()._actions_column(page)

        if addable and not page.template.enforce_leaf:
            actions.insert(
                0,
                '<a href="add/?parent={}" title="{}">'
                '<img src="{}" alt="{}" />'
                "</a>".format(
                    page.pk,
                    _("Add child page"),
                    static("feincms/img/icon_addlink.gif"),
                    _("Add child page"),
                ),
            )
        actions.insert(
            0,
            '<a href="{}" title="{}"><img src="{}" alt="{}" /></a>'.format(
                preview_url,
                _("View on site"),
                static("feincms/img/selector-search.gif"),
                _("View on site"),
            ),
        )
        return actions

    def _page_from_parameter(self, request, parameter):
        """
        Return the page named by a GET parameter, if the user may see it in
        this admin
        """
        try:
            return self.get_queryset(request).get(pk=request.GET[parameter])
        except (KeyError, ValueError, ValidationError, self.model.DoesNotExist):
            return None

    def _translation_of(self, request):
        return self._page_from_parameter(request, "translation_of")

    def get_changeform_initial_data(self, request):
        initial = super().get_changeform_initial_data(request)
        # The form prefills fields from the parent and from the original
        # translation
        for parameter in ["parent", "translation_of"]:
            if parameter in initial and (
                self._page_from_parameter(request, parameter) is None
            ):
                del initial[parameter]
        return initial

    def add_view(self, request, **kwargs):
        kwargs["form_url"] = request.get_full_path()  # Preserve GET parameters
        if "translation_of" in request.GET and "language" in request.GET:
            original = self._translation_of(request)
            if original is not None:
                language_code = request.GET["language"]
                language = dict(django_settings.LANGUAGES).get(language_code, "")
                kwargs["extra_context"] = {
                    "adding_translation": True,
                    "title": _('Add %(language)s translation of "%(page)s"')
                    % {"language": language, "page": original},
                    "language_name": language,
                    "translation_of": original,
                }
        return super().add_view(request, **kwargs)

    def response_add(self, request, obj, *args, **kwargs):
        response = super().response_add(request, obj, *args, **kwargs)
        if (
            "parent" in request.GET
            and "_addanother" in request.POST
            and response.status_code in (301, 302)
        ):
            # Preserve GET parameters if we are about to add another page
            response["Location"] += "?parent={}".format(request.GET["parent"])

        if (
            "translation_of" in request.GET
            and "_copy_content_from_original" in request.POST
        ):
            # Copy all contents
            for content_type in obj._feincms_content_types:
                if content_type.objects.filter(parent=obj).exists():
                    # Short-circuit processing -- don't copy any contents if
                    # newly added object already has some
                    return response

            original = self._translation_of(request)
            # original_translation only exists with the translations extension
            original = getattr(original, "original_translation", None)
            # Only copy what the user may see and could have added themselves
            if original is not None and self.has_view_permission(request, original):
                obj.copy_content_from(
                    original,
                    content_types=[
                        content_type
                        for content_type in obj._feincms_content_types
                        if self.can_add_content(request, content_type)
                    ],
                )
                obj.save()

                self.message_user(
                    request,
                    _(
                        "The content from the original translation has been copied"
                        " to the newly created page."
                    ),
                )

        return response

    def change_view(self, request, object_id, **kwargs):
        try:
            return super().change_view(request, object_id, **kwargs)
        except PermissionDenied:
            messages.add_message(
                request,
                messages.ERROR,
                _("You don't have the necessary permissions to edit this object"),
            )
        return HttpResponseRedirect(reverse("admin:page_page_changelist"))

    def has_delete_permission(self, request, obj=None):
        if not settings.FEINCMS_SINGLETON_TEMPLATE_DELETION_ALLOWED:
            if obj and obj.template.singleton:
                return False
        return super().has_delete_permission(request, obj=obj)

    def changelist_view(self, request, *args, **kwargs):
        _local.visible_pages = list(
            self.model.objects.active().values_list("id", flat=True)
        )
        return super().changelist_view(request, *args, **kwargs)

    @admin.display(description=_("is active"))
    def is_visible_admin(self, page):
        """
        Instead of just showing an on/off boolean, also indicate whether this
        page is not visible because of publishing dates or inherited status.
        """
        if page.parent_id and page.parent_id not in _local.visible_pages:
            # parent page's invisibility is inherited
            if page.id in _local.visible_pages:
                _local.visible_pages.remove(page.id)
            return tree_editor.ajax_editable_boolean_cell(
                page, "active", override=False, text=_("inherited")
            )

        if page.active and page.id not in _local.visible_pages:
            # is active but should not be shown, so visibility limited by
            # extension: show a "not active"
            return tree_editor.ajax_editable_boolean_cell(
                page, "active", override=False, text=_("extensions")
            )

        return tree_editor.ajax_editable_boolean_cell(page, "active")

    is_visible_admin.editable_boolean_field = "active"

    # active toggle needs more sophisticated result function
    def is_visible_recursive(self, page):
        # Have to refresh visible_pages here, because TreeEditor.toggle_boolean
        # will have changed the value when inside this code path.
        _local.visible_pages = list(
            self.model.objects.active().values_list("id", flat=True)
        )

        retval = []
        for c in page.get_descendants(include_self=True):
            retval.append(self.is_visible_admin(c))
        return retval

    is_visible_admin.editable_boolean_result = is_visible_recursive


# ------------------------------------------------------------------------
# ------------------------------------------------------------------------
