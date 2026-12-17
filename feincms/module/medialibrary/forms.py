# ------------------------------------------------------------------------
# ------------------------------------------------------------------------


import os

from django import forms
from django.utils.translation import gettext_lazy as _

from feincms import settings

from . import logger
from .fields import AdminFileWithPreviewWidget
from .models import Category, MediaFile


# ------------------------------------------------------------------------
class MediaCategoryAdminForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = "__all__"

    def clean_parent(self):
        # Categories have two levels: only root categories can be chosen as
        # parents (limit_choices_to), and categories with subcategories have
        # to stay at the root.
        data = self.cleaned_data["parent"]
        if data is not None and self.instance.pk and self.instance.children.exists():
            raise forms.ValidationError(
                _("Categories with subcategories cannot have a parent.")
            )

        return data

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["parent"].queryset = self.fields["parent"].queryset.exclude(
            pk=self.instance.pk
        )


# ------------------------------------------------------------------------
class MediaFileAdminForm(forms.ModelForm):
    class Meta:
        model = MediaFile
        widgets = {"file": AdminFileWithPreviewWidget}
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        if settings.FEINCMS_MEDIAFILE_OVERWRITE and self.instance.id:
            field = self.instance.file.field
            # Check the method, not the field: MediaFile.reconfigure() might
            # have replaced it since
            if not getattr(field.generate_filename, "_feincms_overwrite", False):
                original_generate = field.generate_filename

                def _gen_fname(instance, filename):
                    if instance.id and hasattr(instance, "original_name"):
                        logger.info(
                            f"Overwriting file {instance.original_name} with new data"
                        )
                        instance.file.storage.delete(instance.original_name)
                        return instance.original_name

                    return original_generate(instance, filename)

                _gen_fname._feincms_overwrite = True
                field.generate_filename = _gen_fname

    def clean_file(self):
        if settings.FEINCMS_MEDIAFILE_OVERWRITE and self.instance.id:
            _new_base, new_ext = os.path.splitext(self.cleaned_data["file"].name)
            _old_base, old_ext = os.path.splitext(self.instance.file.name)

            if new_ext.lower() != old_ext.lower():
                raise forms.ValidationError(
                    _(
                        "Cannot overwrite with different file type (attempt to"
                        " overwrite a %(old_ext)s with a %(new_ext)s)"
                    )
                    % {"old_ext": old_ext, "new_ext": new_ext}
                )

            self.instance.original_name = self.instance.file.name

        return self.cleaned_data["file"]


# ------------------------------------------------------------------------
