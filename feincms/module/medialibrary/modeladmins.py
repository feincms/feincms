# ------------------------------------------------------------------------
# ------------------------------------------------------------------------


import logging
import os
import zipfile

from django import forms
from django.contrib import admin, messages
from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.contrib.auth.decorators import permission_required
from django.contrib.sites.shortcuts import get_current_site
from django.core.files.images import get_image_dimensions
from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.template.defaultfilters import filesizeformat
from django.urls import reverse
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _, ngettext
from django.views.decorators.csrf import csrf_protect

from feincms.extensions import ExtensionModelAdmin
from feincms.translations import admin_translationinline, lookup_translations
from feincms.utils import shorten_string

from .forms import MediaCategoryAdminForm, MediaFileAdminForm
from .models import Category, MediaFile, MediaFileTranslation
from .thumbnail import admin_thumbnail
from .zip import import_zipfile


logger = logging.getLogger(__name__)


# -----------------------------------------------------------------------
class CategoryAdmin(admin.ModelAdmin):
    form = MediaCategoryAdminForm
    list_display = ["path"]
    list_filter = ["parent"]
    list_per_page = 25
    search_fields = ["title"]
    prepopulated_fields = {"slug": ("title",)}


# ------------------------------------------------------------------------
def categories_for(request):
    """
    Return the categories the user may see in the admin: through the category
    admin's queryset, if it is registered
    """
    category_admin = admin.site._registry.get(Category)
    if category_admin is None:
        return Category.objects.all()
    return category_admin.get_queryset(request)


def mediafiles_for(request):
    """
    Return the media files the user may see in the admin: through the media
    file admin's queryset, if it is registered
    """
    mediafile_admin = admin.site._registry.get(MediaFile)
    if mediafile_admin is None:
        return MediaFile.objects.all()
    return mediafile_admin.get_queryset(request)


@admin.action(
    description=_("Add selected media files to category"),
    permissions=["change"],
)
def assign_category(modeladmin, request, queryset):
    class AddCategoryForm(forms.Form):
        _selected_action = forms.CharField(widget=forms.MultipleHiddenInput)
        category = forms.ModelChoiceField(categories_for(request))

    form = None
    if "apply" in request.POST:
        form = AddCategoryForm(request.POST)
        if form.is_valid():
            category = form.cleaned_data["category"]

            count = 0
            for mediafile in queryset:
                category.mediafile_set.add(mediafile)
                count += 1

            message = ngettext(
                "Successfully added %(count)d media file to %(category)s.",
                "Successfully added %(count)d media files to %(category)s.",
                count,
            ) % {"count": count, "category": category}
            modeladmin.message_user(request, message)
            return HttpResponseRedirect(request.get_full_path())
    if "cancel" in request.POST:
        return HttpResponseRedirect(request.get_full_path())

    if not form:
        form = AddCategoryForm(
            initial={"_selected_action": request.POST.getlist(ACTION_CHECKBOX_NAME)}
        )

    return render(
        request,
        "admin/medialibrary/add_to_category.html",
        {"mediafiles": queryset, "category_form": form, "opts": modeladmin.model._meta},
    )


# -------------------------------------------------------------------------
@admin.action(
    description=_("Export selected media files as zip file"),
    permissions=["change"],
)
def save_as_zipfile(modeladmin, request, queryset):
    from .zip import export_zipfile

    site = get_current_site(request)
    try:
        zip_name = export_zipfile(site, queryset)
        messages.info(request, _("ZIP file exported as %s") % zip_name)
    except OSError as e:
        logger.warning("ZIP file export failed", exc_info=True)
        messages.error(request, _("ZIP file export failed: %s") % e)
        return

    storage = modeladmin.model._meta.get_field("file").storage
    return HttpResponseRedirect(storage.url(zip_name))


# ------------------------------------------------------------------------
class MediaFileAdmin(ExtensionModelAdmin):
    form = MediaFileAdminForm

    save_on_top = True
    date_hierarchy = "created"
    inlines = [admin_translationinline(MediaFileTranslation)]
    list_display = ["admin_thumbnail", "__str__", "file_info", "formatted_created"]
    list_display_links = ["__str__"]
    list_filter = ["type", "categories"]
    list_per_page = 25
    search_fields = ["copyright", "file", "translations__caption"]
    filter_horizontal = ("categories",)
    actions = [assign_category, save_as_zipfile]

    def get_urls(self):
        from django.urls import path

        return [
            path(
                "mediafile-bulk-upload/",
                self.admin_site.admin_view(MediaFileAdmin.bulk_upload),
                {},
                name="mediafile_bulk_upload",
            )
        ] + super().get_urls()

    def changelist_view(self, request, extra_context=None):
        if extra_context is None:
            extra_context = {}
        extra_context["categories"] = categories_for(request).order_by("title")
        return super().changelist_view(request, extra_context=extra_context)

    @admin.display(description=_("Preview"))
    def admin_thumbnail(self, obj):
        image = admin_thumbnail(obj)
        if image:
            return format_html(
                '<a href="{}" target="_blank"><img src="{}" alt="" /></a>',
                obj.file.url,
                image,
            )
        return ""

    @admin.display(
        description=_("file size"),
        ordering="file_size",
    )
    def formatted_file_size(self, obj):
        return filesizeformat(obj.file_size)

    @admin.display(
        description=_("created"),
        ordering="created",
    )
    def formatted_created(self, obj):
        return obj.created.strftime("%Y-%m-%d")

    @admin.display(
        description=_("file type"),
        ordering="type",
    )
    def file_type(self, obj):
        t = obj.filetypes_dict[obj.type]
        if obj.type == "image":
            # get_image_dimensions is expensive / slow if the storage is not
            # local filesystem (indicated by availability the path property)
            try:
                obj.file.path
            except NotImplementedError:
                return t
            try:
                d = get_image_dimensions(obj.file.file, close=True)
                if d:
                    return format_html("{} {}&times;{}", t, d[0], d[1])
            except (OSError, TypeError, ValueError) as e:
                return format_html("{} ({})", t, e)
        return t

    @admin.display(
        description=_("file info"),
        ordering="file",
    )
    def file_info(self, obj):
        """
        Method for showing the file name in admin.

        Note: This also includes a hidden field that can be used to extract
        the file name later on, this can be used to access the file name from
        JS, like for example a TinyMCE connector shim.
        """
        return format_html(
            '<input type="hidden" class="medialibrary_file_path"'
            ' name="_media_path_{}" value="{}" id="_refkey_{}" />'
            " {} <br />{}, {}",
            obj.id,
            obj.file.name,
            obj.id,
            shorten_string(os.path.basename(obj.file.name), max_length=40),
            self.file_type(obj),
            self.formatted_file_size(obj),
        )

    @staticmethod
    @csrf_protect
    @permission_required("medialibrary.add_mediafile")
    def bulk_upload(request):
        # The form's checkbox has no value, so browsers send "on"
        overwrite = request.POST.get("overwrite") == "on"
        if overwrite and not request.user.has_perms(
            ["medialibrary.change_mediafile", "medialibrary.delete_mediafile"]
        ):
            messages.error(
                request,
                _("You do not have permission to overwrite existing media files."),
            )
        elif request.method == "POST" and "data" in request.FILES:
            try:
                category_id = request.POST.get("category")
                if (
                    category_id
                    and not categories_for(request).filter(pk=int(category_id)).exists()
                ):
                    raise Category.DoesNotExist
                count = import_zipfile(
                    category_id,
                    overwrite,
                    request.FILES["data"],
                    # Categories of an export need their own permission
                    create_categories=request.user.has_perm(
                        "medialibrary.add_category"
                    ),
                    # Don't replace media files hidden from the user
                    mediafiles=mediafiles_for(request),
                )
                messages.info(request, _("%d files imported") % count)
            except Category.DoesNotExist:
                messages.error(request, _("ZIP import failed: Unknown category."))
            except (zipfile.BadZipFile, OSError, ValueError) as e:
                # ValueError: a malformed category id
                logger.warning("ZIP import failed", exc_info=True)
                messages.error(request, _("ZIP import failed: %s") % e)
        else:
            messages.error(request, _("No input file given"))

        return HttpResponseRedirect(reverse("admin:medialibrary_mediafile_changelist"))

    def get_queryset(self, request):
        return super().get_queryset(request).transform(lookup_translations())

    def save_model(self, request, obj, form, change):
        if obj.id:
            obj.purge_translation_cache()
        return super().save_model(request, obj, form, change)


# ------------------------------------------------------------------------
