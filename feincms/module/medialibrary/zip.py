# ------------------------------------------------------------------------
# ------------------------------------------------------------------------
#
#  Created by Martin J. Laubach on 2011-12-07
#  Copyright (c) 2011 Martin J. Laubach. All rights reserved.
#
# ------------------------------------------------------------------------


import json
import logging
import posixpath
import shutil
import tempfile
import zipfile
from datetime import timedelta
from typing import IO

from django.core.files import File
from django.core.files.base import ContentFile
from django.db import models
from django.template.defaultfilters import slugify
from django.utils import timezone
from django.utils.crypto import get_random_string

from .models import Category, MediaFile, MediaFileTranslation


logger = logging.getLogger(__name__)

# ------------------------------------------------------------------------
export_magic = "feincms-export-01"


# ------------------------------------------------------------------------
def _sanitized_dir(filename):
    """
    Return the directory part of a ZIP entry's name with every component
    slugified. Empty components, ``.`` and ``..`` are dropped, so the result
    is always a relative path below the storage's root.
    """
    parts = (slugify(part) for part in filename.split("/")[:-1])
    return "/".join(part for part in parts if part)


# ------------------------------------------------------------------------
def _json_or_empty(data: bytes) -> dict:
    """
    Parse a ZIP comment as a JSON object. Empty, invalid and non-object JSON
    yields an empty dict, so the comment is treated as carrying no metadata.
    """

    try:
        value = json.loads(data)
    except ValueError:  # includes JSONDecodeError and UnicodeDecodeError
        return {}
    return value if isinstance(value, dict) else {}


def _is_id(value) -> bool:
    """
    Whether a value from an export's metadata can be a category id. Other
    values are skipped; unhashable ones would raise when used as dict keys.
    """

    return isinstance(value, int | str)


def _import_categories(
    archive_info: dict, *, create_categories: bool
) -> dict[int | str, Category]:
    """
    Find or create the categories listed in an export's archive comment.
    Returns a map from the categories' ids in the export to the categories.
    Without ``create_categories``, missing categories are skipped.
    """

    entries = archive_info.get("categories")
    if not isinstance(entries, list):
        return {}

    def level(cat):
        # Non-numeric levels sort last instead of failing to compare
        value = cat.get("level")
        return value if isinstance(value, int | float) else 999

    category_id_map = {}
    # Sorted by level, so parents are mapped before their children
    for cat in sorted(
        (
            cat
            for cat in entries
            if isinstance(cat, dict)
            and _is_id(cat.get("id"))
            and isinstance(cat.get("slug"), str)
            and isinstance(cat.get("title"), str)
        ),
        key=level,
    ):
        # Not get_or_create(): slugs aren't unique, so several categories may
        # match. Any one of them will do.
        new_cat = Category.objects.filter(slug=cat["slug"], title=cat["title"]).first()
        if new_cat is None:
            if not create_categories:
                continue
            # Only newly created categories get the parent from the export;
            # existing ones are left as they are.
            parent = cat.get("parent")
            new_cat = Category.objects.create(
                slug=cat["slug"],
                title=cat["title"],
                parent=category_id_map.get(parent) if _is_id(parent) else None,
            )
        category_id_map[cat["id"]] = new_cat
    return category_id_map


def _apply_metadata(
    mf: MediaFile, entry_info: dict, category_id_map: dict[int | str, Category]
) -> bool:
    """
    Add the translations and categories from an entry's comment to the media
    file. Returns whether at least one translation was saved.
    """

    found_metadata = False
    max_length = MediaFileTranslation._meta.get_field("language_code").max_length
    translations = entry_info.get("translations")
    for tr in translations if isinstance(translations, list) else []:
        # Skip incomplete translations and those whose language code doesn't
        # fit the column; if none is left, the caller falls back to a caption
        # derived from the file name.
        if not isinstance(tr, dict) or "caption" not in tr:
            continue
        lang = tr.get("lang")
        if not isinstance(lang, str) or not 0 < len(lang) <= max_length:
            continue
        mt, _mt_created = MediaFileTranslation.objects.get_or_create(
            parent=mf, language_code=lang
        )
        # The columns are NOT NULL
        mt.caption = tr["caption"] or ""
        mt.description = tr.get("description") or ""
        mt.save()
        found_metadata = True

    # Ids missing from the archive's category list are skipped, and so are
    # values that can't be ids at all.
    cat_ids = entry_info.get("categories", [])
    mf.categories.set(
        [
            category_id_map[cat_id]
            for cat_id in (cat_ids if isinstance(cat_ids, list) else [])
            if _is_id(cat_id) and cat_id in category_id_map
        ]
    )
    return found_metadata


def _import_entry(
    z: zipfile.ZipFile,
    zi: zipfile.ZipInfo,
    *,
    overwrite: bool,
    is_export_file: bool,
    category_id_map: dict[int | str, Category],
    category: Category | None,
    mediafiles: models.QuerySet[MediaFile],
) -> bool:
    """
    Import one ZIP entry as a media file. Returns ``False`` if the entry is
    skipped: directories, hidden files and names without an extension.
    """

    if zi.filename.endswith("/"):
        return False
    # Entry names and storage names always use "/", whatever the OS (os.path
    # would use "\\" on Windows). posixpath rather than PurePosixPath: its
    # suffix handling differs between Python versions (e.g. "a." since 3.14).
    bname = posixpath.basename(zi.filename)
    if not bname or bname.startswith(".") or "." not in bname:
        return False

    fname, ext = posixpath.splitext(bname)
    # slugify() drops everything but ASCII letters and digits, which might
    # leave nothing at all (e.g. "中文.jpg")
    target_fname = f"{slugify(fname) or 'file'}{ext.lower()}"
    target_path = posixpath.join(_sanitized_dir(zi.filename), target_fname)

    # An entry without usable metadata (e.g. a file added to an export later
    # on) is imported like an entry of a plain zip file.
    entry_info = _json_or_empty(zi.comment) if is_export_file else {}

    # By ZipInfo, not by name: with duplicate names, a name always reads the
    # last entry. Read before deleting anything below, so that a corrupt entry
    # doesn't cost the existing file.
    content = ContentFile(z.read(zi))

    mf = None
    if overwrite:
        # The file field isn't unique. A media file outside of mediafiles
        # isn't replaced; the storage saves the entry under a new name.
        mf = mediafiles.filter(file=target_path).first()
        if mf is not None:
            mf.file.delete(save=False)

    if mf is None:
        mf = MediaFile()
    # The column is NOT NULL
    mf.copyright = entry_info.get("copyright") or ""
    if overwrite:
        # Store the file at its path from the ZIP file instead of the field's
        # upload_to. (Don't change upload_to, it is shared by all media
        # files.)
        mf.file = mf.file.storage.save(
            target_path, content, max_length=mf.file.field.max_length
        )
    else:
        mf.file.save(target_fname, content, save=False)
    mf.save()

    found_metadata = False
    if entry_info:
        found_metadata = _apply_metadata(mf, entry_info, category_id_map)

    if not found_metadata:
        # When overwriting, the media file may already have a translation in
        # the default language; keep its caption, it may have been edited
        # since.
        MediaFileTranslation.objects.get_or_create(
            parent=mf,
            language_code=MediaFileTranslation._meta.get_field(
                "language_code"
            ).get_default(),
            defaults={"caption": fname.replace("_", " ")},
        )

    if category:
        mf.categories.add(category)

    return True


def import_zipfile(
    category_id: int | str | None,
    overwrite: bool,
    data: IO[bytes],
    *,
    create_categories: bool = True,
    mediafiles: models.QuerySet[MediaFile] | None = None,
) -> int:
    """
    Import a collection of media files from a zip file.

    category_id: if set, the pk of a Category that all uploaded
        files will have added (e.g. category "newly uploaded files")
    overwrite: attempt to overwrite existing files. This might
        not work with non-trivial storage handlers
    create_categories: create the categories of an export which don't
        exist yet; if false, files are only added to existing categories
    mediafiles: the media files which may be overwritten, e.g. the media
        file admin's queryset for the current user; defaults to all

    Missing or malformed metadata of an export is skipped instead of aborting
    the import. (A transaction wouldn't make a failed import atomic anyway:
    files already written to the storage aren't rolled back.)
    """
    category = None
    if category_id:
        category = Category.objects.get(pk=int(category_id))

    # Closing the ZipFile doesn't close a file object passed in as data
    with zipfile.ZipFile(data) as z:
        # Peek into zip file to find out whether it contains meta information
        archive_info = _json_or_empty(z.comment)
        is_export_file = archive_info.get("export_magic") == export_magic

        # If meta information, do we need to create any categories?
        # Also build translation map for category ids.
        category_id_map = (
            _import_categories(archive_info, create_categories=create_categories)
            if is_export_file
            else {}
        )

        return sum(
            _import_entry(
                z,
                zi,
                overwrite=overwrite,
                is_export_file=is_export_file,
                category_id_map=category_id_map,
                category=category,
                mediafiles=(
                    MediaFile.objects.all() if mediafiles is None else mediafiles
                ),
            )
            for zi in z.infolist()
        )


# ------------------------------------------------------------------------
EXPORT_DIR = "feincms_exports"
EXPORT_MAX_AGE = timedelta(days=1)

ZIP_MIN_DATE_TIME = (1980, 1, 1, 0, 0, 0)
ZIP_MAX_DATE_TIME = (2107, 12, 31, 23, 59, 58)


def export_zipfile(site, queryset):
    """
    Export the media files to a ZIP file in the media files' storage and
    return its name
    """
    storage = MediaFile._meta.get_field("file").storage
    _delete_old_exports(storage)

    # The storage is usually publicly served. The random part (25 chars of
    # a-z0-9, about 129 bits) makes the URL unguessable; only the admin user
    # who is redirected there learns it.
    now = timezone.now()
    nonce = get_random_string(25, "abcdefghijklmnopqrstuvwxyz0123456789")
    zip_name = f"export_{slugify(site.domain)}_{now:%Y%m%d}_{nonce}.zip"

    # Built locally first, the storage might not support writing in place
    # (e.g. S3)
    with tempfile.TemporaryFile() as tmp:
        with zipfile.ZipFile(tmp, "w") as zip_file:
            _write_export(zip_file, queryset)
        tmp.seek(0)
        return storage.save(posixpath.join(EXPORT_DIR, zip_name), File(tmp))


def _delete_old_exports(storage):
    try:
        _dirs, files = storage.listdir(EXPORT_DIR)
    except (NotImplementedError, OSError):
        # Missing directory or a storage which can't list
        return

    cutoff = timezone.now() - EXPORT_MAX_AGE
    for name in files:
        if not name.startswith("export_"):
            continue
        path = posixpath.join(EXPORT_DIR, name)
        try:
            if storage.get_modified_time(path) < cutoff:
                storage.delete(path)
        except (NotImplementedError, OSError):
            logger.warning("Could not delete the old export %s", path, exc_info=True)


def _write_export(zip_file, queryset):
    queryset = queryset.prefetch_related("categories", "translations")

    # Category.path_list() climbs up the parents one query at a time
    path_lists = {}

    def path_list(cat):
        if cat.pk not in path_lists:
            path_lists[cat.pk] = cat.path_list()
        return path_lists[cat.pk]

    # Save the used categories in the zip file's global comment
    used_categories = set()
    for mf in queryset:
        for cat in mf.categories.all():
            used_categories.update(path_list(cat))

    info = {
        "export_magic": export_magic,
        "categories": [
            {
                "id": cat.id,
                "title": cat.title,
                "slug": cat.slug,
                "parent": cat.parent_id or 0,
                "level": len(path_list(cat)),
            }
            for cat in used_categories
        ],
    }
    zip_file.comment = json.dumps(info).encode()

    for mf in queryset:
        info = json.dumps(
            {
                "copyright": mf.copyright,
                "categories": [cat.id for cat in mf.categories.all()],
                "translations": [
                    {
                        "lang": t.language_code,
                        "caption": t.caption,
                        "description": t.description,
                    }
                    for t in mf.translations.all()
                ],
            }
        )

        zip_info = zipfile.ZipInfo(
            filename=mf.file.name, date_time=_zip_date_time(_modified_time(mf))
        )
        zip_info.comment = info.encode()
        with mf.file.open("rb") as src, zip_file.open(zip_info, "w") as dest:
            shutil.copyfileobj(src, dest)


def _zip_date_time(dt):
    """
    Return the date and time for a ZIP entry, clamped to the range ZIP can
    store (1980 to 2107). ``ZipInfo`` raises for earlier years, writing it for
    later ones; ``strict_timestamps=False`` only applies to
    ``ZipInfo.from_file()``, so clamp like it does.
    """
    return max(ZIP_MIN_DATE_TIME, min(dt.timetuple()[:6], ZIP_MAX_DATE_TIME))


def _modified_time(mf):
    """
    Return the local modification time of the media file's file, or its
    creation date if the storage doesn't know it
    """
    try:
        dt = mf.file.storage.get_modified_time(mf.file.name)
    except (NotImplementedError, OSError):
        dt = mf.created
    return timezone.localtime(dt) if timezone.is_aware(dt) else dt
