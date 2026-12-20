import io
import json
import os
import shutil
import tempfile
import time
import warnings
import zipfile
from unittest import mock

from django.contrib import admin
from django.contrib.auth.models import Permission, User
from django.contrib.sites.models import Site
from django.core.files.storage import InMemoryStorage, default_storage
from django.test import TestCase, override_settings

from feincms import settings as feincms_settings
from feincms.admin.filters import CategoryFieldListFilter
from feincms.module.medialibrary.forms import MediaFileAdminForm
from feincms.module.medialibrary.models import Category, MediaFile
from feincms.module.medialibrary.zip import (
    _write_export,
    export_magic,
    export_zipfile,
    import_zipfile,
)
from feincms.module.page.models import Page


PAYLOAD = "<svg onload=alert(1)>"


class AdminListFilterEscapingTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser("admin", "admin@example.com", "pw")
        self.client.force_login(self.user)

    def test_parent_filter_escapes_titles(self):
        site = Site.objects.get_current()
        parent = Page.objects.create(
            title=PAYLOAD, slug="parent", template_key="base", site=site
        )
        child = Page.objects.create(
            title="Child", slug="child", parent=parent, template_key="base", site=site
        )
        Page.objects.create(
            title="Grandchild",
            slug="grandchild",
            parent=child,
            template_key="base",
            site=site,
        )

        response = self.client.get("/admin/page/page/")
        self.assertContains(response, "?parent__exact=%s" % parent.pk)
        self.assertNotContains(response, PAYLOAD)
        self.assertContains(response, "&lt;svg onload=alert(1)&gt;")
        # The indentation of nested pages is still rendered as HTML
        self.assertContains(response, ">&nbsp;&nbsp;Child<")

    def test_category_filter_escapes_titles(self):
        category = Category.objects.create(title=PAYLOAD, slug="xss")
        mediafile = MediaFile.objects.create(file="somefile.jpg")
        mediafile.categories.add(category)

        response = self.client.get("/admin/medialibrary/mediafile/")
        self.assertContains(response, "?categories__exact=%s" % category.pk)
        self.assertNotContains(response, PAYLOAD)
        self.assertContains(response, "&lt;svg onload=alert(1)&gt; (1)")


class MediaLibraryZipImportTest(TestCase):
    def setUp(self):
        self.media_root = tempfile.mkdtemp()
        media_root = override_settings(MEDIA_ROOT=self.media_root)
        media_root.enable()
        self.addCleanup(media_root.disable)
        self.addCleanup(shutil.rmtree, self.media_root)

        self.user = User.objects.create_superuser("admin", "admin@example.com", "pw")
        self.client.force_login(self.user)

    def zipfile(self, *names):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for name in names:
                z.writestr(name, "content")
        buf.seek(0)
        return buf

    def export_zip(self, entries, categories=()):
        """
        Build a FeinCMS export in memory. ``entries`` maps file names to their
        comments; ``bytes`` are used as they are, anything else as JSON.
        """

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.comment = json.dumps(
                {"export_magic": export_magic, "categories": list(categories)}
            ).encode()
            for name, comment in entries.items():
                info = zipfile.ZipInfo(name)
                info.comment = (
                    comment
                    if isinstance(comment, bytes)
                    else json.dumps(comment).encode()
                )
                z.writestr(info, "content")
        buf.seek(0)
        return buf

    def captions(self, name):
        mediafile = MediaFile.objects.get(file__endswith=name)
        return sorted(mediafile.translations.values_list("language_code", "caption"))

    def caption(self, name):
        return MediaFile.objects.get(file__endswith=name).translations.get().caption

    def category_slugs(self, name):
        mediafile = MediaFile.objects.get(file__endswith=name)
        return sorted(mediafile.categories.values_list("slug", flat=True))

    def test_file_info_escapes_file_name(self):
        # A file name as written by older versions of the ZIP import
        name = f'medialibrary/x">{PAYLOAD}/pwn.txt'
        os.makedirs(os.path.dirname(os.path.join(self.media_root, name)))
        with open(os.path.join(self.media_root, name), "w") as f:
            f.write("content")
        MediaFile.objects.create(file=name)

        response = self.client.get("/admin/medialibrary/mediafile/")
        self.assertNotContains(response, PAYLOAD)
        self.assertContains(
            response, 'value="medialibrary/x&quot;&gt;&lt;svg onload=alert(1)&gt;/'
        )

    def test_import_sanitizes_directories(self):
        count = import_zipfile(
            None,
            True,
            self.zipfile(
                f'medialibrary/x">{PAYLOAD}/pwn.txt',
                "../../../etc/passwd.txt",
                "/absolute/path.txt",
            ),
        )
        self.assertEqual(count, 3)
        self.assertEqual(
            sorted(MediaFile.objects.values_list("file", flat=True)),
            [
                "absolute/path.txt",
                "etc/passwd.txt",
                "medialibrary/xsvg-onloadalert1/pwn.txt",
            ],
        )

    def test_import_does_not_change_upload_to(self):
        upload_to = MediaFile._meta.get_field("file").upload_to
        import_zipfile(None, True, self.zipfile("some/dir/first.txt"))
        self.assertEqual(MediaFile._meta.get_field("file").upload_to, upload_to)

        import_zipfile(None, False, self.zipfile("other/dir/second.txt"))
        second = MediaFile.objects.get(file__endswith="second.txt")
        self.assertFalse(second.file.name.startswith("some/dir/"))
        self.assertTrue(
            second.file.name.startswith(
                feincms_settings.FEINCMS_MEDIALIBRARY_UPLOAD_TO.split("%")[0]
            )
        )

    def test_import_duplicate_entry_names(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z, warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)  # "Duplicate name"
            z.writestr("a.txt", "one")
            z.writestr("a.txt", "two")
        buf.seek(0)

        self.assertEqual(import_zipfile(None, False, buf), 2)
        contents = []
        for mediafile in MediaFile.objects.all():
            with mediafile.file.open("rb") as f:
                contents.append(f.read())
        self.assertEqual(sorted(contents), [b"one", b"two"])

    def test_import_overwrite_twice_keeps_caption(self):
        self.assertEqual(import_zipfile(None, True, self.zipfile("dir/a_b.txt")), 1)
        translation = MediaFile.objects.get().translations.get()
        self.assertEqual(translation.caption, "a b")
        translation.caption = "Edited"
        translation.save()

        # Used to fail with an IntegrityError: the fallback caption was added
        # as a second translation in the same language
        self.assertEqual(import_zipfile(None, True, self.zipfile("dir/a_b.txt")), 1)
        mediafile = MediaFile.objects.get()
        self.assertEqual(mediafile.file.name, "dir/a_b.txt")
        self.assertEqual(
            list(mediafile.translations.values_list("caption", flat=True)), ["Edited"]
        )

    def test_import_overwrite_corrupt_entry_keeps_file(self):
        import_zipfile(None, True, self.zipfile("dir/a.txt"))

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("dir/a.txt", "replaced")
        # Breaks the CRC check when reading the entry
        corrupt = io.BytesIO(buf.getvalue().replace(b"replaced", b"REPLACED"))
        with self.assertRaises(zipfile.BadZipFile):
            import_zipfile(None, True, corrupt)

        with MediaFile.objects.get().file.open("rb") as f:
            self.assertEqual(f.read(), b"content")

    def test_import_unslugifiable_name(self):
        self.assertEqual(import_zipfile(None, True, self.zipfile("dir/中文.txt")), 1)
        self.assertEqual(MediaFile.objects.get().file.name, "dir/file.txt")

    def test_import_overwrite_duplicate_rows(self):
        import_zipfile(None, True, self.zipfile("dir/a.txt"))
        MediaFile.objects.create(file="dir/a.txt")

        self.assertEqual(import_zipfile(None, True, self.zipfile("dir/a.txt")), 1)
        self.assertEqual(MediaFile.objects.filter(file="dir/a.txt").count(), 2)

    def test_export_without_local_storage(self):
        field = MediaFile._meta.get_field("file")
        with mock.patch.object(field, "storage", InMemoryStorage()):
            import_zipfile(None, False, self.zipfile("first.txt"))
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                _write_export(z, MediaFile.objects.all())

        buf.seek(0)
        with zipfile.ZipFile(buf) as z:
            (zi,) = z.infolist()
            self.assertEqual(z.read(zi), b"content")
            self.assertEqual(json.loads(zi.comment)["translations"][0]["lang"], "en")

    def test_export(self):
        import_zipfile(None, False, self.zipfile("first.txt"))
        mediafile = MediaFile.objects.get()
        category = Category.objects.create(title="Category", slug="category")
        mediafile.categories.add(category)

        response = self.client.post(
            "/admin/medialibrary/mediafile/",
            {
                "action": "save_as_zipfile",
                "_selected_action": [mediafile.pk],
                "index": 0,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("/media/feincms_exports/"))
        name = response["Location"].rsplit("/", 1)[-1]
        # Not guessable: the name ends in about 129 random bits
        self.assertRegex(name, r"^export_[\w-]+_\d{8}_[a-z0-9]{25}\.zip$")

        path = os.path.join(self.media_root, "feincms_exports", name)
        with zipfile.ZipFile(path) as z:
            self.assertEqual(z.namelist(), [mediafile.file.name])
            self.assertEqual(z.read(mediafile.file.name), b"content")
            self.assertEqual(json.loads(z.comment)["categories"][0]["slug"], "category")

    def test_export_clamps_timestamps(self):
        import_zipfile(None, False, self.zipfile("old.txt", "future.txt"))
        for name, timestamp in [
            ("old.txt", 1),  # 1970
            ("future.txt", 7258118400),  # 2200
        ]:
            path = default_storage.path(
                MediaFile.objects.get(file__endswith=name).file.name
            )
            os.utime(path, (timestamp, timestamp))

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            _write_export(z, MediaFile.objects.order_by("file"))

        buf.seek(0)
        with zipfile.ZipFile(buf) as z:
            self.assertEqual(
                [(zi.filename.rsplit("/", 1)[-1], zi.date_time) for zi in z.infolist()],
                [
                    ("future.txt", (2107, 12, 31, 23, 59, 58)),
                    ("old.txt", (1980, 1, 1, 0, 0, 0)),
                ],
            )

    def test_export_deletes_old_exports(self):
        import_zipfile(None, False, self.zipfile("first.txt"))
        site = Site.objects.get_current()
        old = export_zipfile(site, MediaFile.objects.all())
        recent = export_zipfile(site, MediaFile.objects.all())
        two_days_ago = time.time() - 2 * 86400
        os.utime(default_storage.path(old), (two_days_ago, two_days_ago))

        new = export_zipfile(site, MediaFile.objects.all())
        self.assertFalse(default_storage.exists(old))
        self.assertTrue(default_storage.exists(recent))
        self.assertTrue(default_storage.exists(new))

    def test_export_to_non_local_storage(self):
        storage = InMemoryStorage()
        field = MediaFile._meta.get_field("file")
        with mock.patch.object(field, "storage", storage):
            import_zipfile(None, False, self.zipfile("first.txt"))
            site = Site.objects.get_current()
            name = export_zipfile(site, MediaFile.objects.all())
            self.assertTrue(name.startswith("feincms_exports/export_"))
            with storage.open(name) as f, zipfile.ZipFile(f) as z:
                self.assertEqual(len(z.namelist()), 1)

    def test_export_import_roundtrip(self):
        import_zipfile(None, False, self.zipfile("first.txt"))
        mediafile = MediaFile.objects.get()
        parent = Category.objects.create(title="Parent", slug="parent")
        child = Category.objects.create(title="Child", slug="child", parent=parent)
        mediafile.categories.add(child)
        mediafile.translations.update(caption="Caption", description="Description")

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            _write_export(z, MediaFile.objects.all())
        buf.seek(0)
        # Rename instead of deleting: deleting media files cascades to content
        # types other test modules register without creating their tables.
        Category.objects.update(slug="old")

        self.assertEqual(import_zipfile(None, False, buf), 1)
        mediafile = MediaFile.objects.exclude(pk=mediafile.pk).get()
        child = mediafile.categories.get()
        self.assertEqual((child.slug, child.parent.slug), ("child", "parent"))
        translation = mediafile.translations.get()
        self.assertEqual(
            (translation.caption, translation.description), ("Caption", "Description")
        )

    def test_import_translation_without_description(self):
        buf = self.export_zip(
            {"first.txt": {"translations": [{"lang": "en", "caption": "Caption"}]}}
        )

        self.assertEqual(import_zipfile(None, False, buf), 1)
        translation = MediaFile.objects.get().translations.get()
        self.assertEqual(
            (translation.caption, translation.description), ("Caption", "")
        )

    def test_import_export_entry_without_metadata(self):
        # e.g. a file added to an export with ``zip`` has an empty comment
        metadata = {"translations": [{"lang": "en", "caption": "Caption"}]}
        buf = self.export_zip(
            {
                "first.txt": metadata,
                "empty_comment.txt": b"",
                "invalid_json.txt": b"{",
                "list.txt": [],
                "null.txt": None,
                "last.txt": metadata,
            }
        )

        self.assertEqual(import_zipfile(None, False, buf), 6)
        self.assertEqual(self.caption("first.txt"), "Caption")
        self.assertEqual(self.caption("last.txt"), "Caption")
        self.assertEqual(self.caption("empty_comment.txt"), "empty comment")
        self.assertEqual(self.caption("invalid_json.txt"), "invalid json")
        self.assertEqual(self.caption("list.txt"), "list")
        self.assertEqual(self.caption("null.txt"), "null")

    def test_import_incomplete_translations(self):
        buf = self.export_zip(
            {
                "no_lang.txt": {"translations": [{"caption": "Caption"}]},
                "no_caption.txt": {"translations": [{"lang": "en"}]},
                "null_lang.txt": {"translations": [{"lang": None, "caption": "C"}]},
                "empty_lang.txt": {"translations": [{"lang": "", "caption": "C"}]},
                "number_lang.txt": {"translations": [{"lang": 5, "caption": "C"}]},
                "long_lang.txt": {"translations": [{"lang": "x" * 11, "caption": "C"}]},
                "null_caption.txt": {"translations": [{"lang": "en", "caption": None}]},
                "mixed.txt": {
                    "translations": [
                        "junk",
                        {"caption": "Caption"},
                        {"lang": "de", "caption": "Deutsch"},
                    ]
                },
                "not_a_list.txt": {"translations": "junk"},
            }
        )

        self.assertEqual(import_zipfile(None, False, buf), 9)
        self.assertEqual(self.caption("no_lang.txt"), "no lang")
        self.assertEqual(self.caption("no_caption.txt"), "no caption")
        self.assertEqual(self.caption("null_lang.txt"), "null lang")
        self.assertEqual(self.caption("empty_lang.txt"), "empty lang")
        self.assertEqual(self.caption("number_lang.txt"), "number lang")
        self.assertEqual(self.caption("long_lang.txt"), "long lang")
        self.assertEqual(self.caption("null_caption.txt"), "")
        self.assertEqual(self.captions("mixed.txt"), [("de", "Deutsch")])
        self.assertEqual(self.caption("not_a_list.txt"), "not a list")

    def test_import_categories_without_translations(self):
        categories = [{"id": 1, "title": "One", "slug": "one", "parent": 0}]
        buf = self.export_zip(
            {
                "first.txt": {"categories": [1]},
                "second.txt": {"categories": 1, "translations": []},
                "third.txt": {"categories": [[1], {"id": 1}, 1]},
            },
            categories,
        )

        self.assertEqual(import_zipfile(None, False, buf), 3)
        self.assertEqual(self.category_slugs("first.txt"), ["one"])
        self.assertEqual(self.caption("first.txt"), "first")
        self.assertEqual(self.category_slugs("second.txt"), [])
        self.assertEqual(self.category_slugs("third.txt"), ["one"])

    def test_import_incomplete_categories(self):
        categories = [
            "junk",
            {"id": 1, "title": "No slug"},
            {"id": 2, "slug": "no-title"},
            {"title": "No id", "slug": "no-id"},
            {"id": 4, "title": "Parent", "slug": "parent", "parent": 0, "level": 1},
            {"id": 5, "title": "Child", "slug": "child", "parent": 4, "level": 2},
        ]
        buf = self.export_zip({"first.txt": {"categories": [1, 2, 4, 5]}}, categories)

        self.assertEqual(import_zipfile(None, False, buf), 1)
        self.assertEqual(self.category_slugs("first.txt"), ["child", "parent"])
        self.assertEqual(
            sorted(Category.objects.values_list("slug", flat=True)),
            ["child", "parent"],
        )
        self.assertEqual(Category.objects.get(slug="child").parent.slug, "parent")

    def test_import_malformed_categories(self):
        categories = [
            {"id": [1], "title": "List id", "slug": "list-id"},
            {"id": 2, "title": None, "slug": "none-title"},
            {"id": 3, "title": "Int slug", "slug": 3},
            {"id": 4, "title": "Parent", "slug": "parent", "level": "1"},
            {"id": 5, "title": "Child", "slug": "child", "parent": [4], "level": 2},
            {"id": 6, "title": "Other", "slug": "other", "parent": {}, "level": None},
        ]
        buf = self.export_zip(
            {"first.txt": {"categories": [1, 2, 3, 4, 5, 6]}}, categories
        )

        self.assertEqual(import_zipfile(None, False, buf), 1)
        self.assertEqual(self.category_slugs("first.txt"), ["child", "other", "parent"])
        self.assertIsNone(Category.objects.get(slug="child").parent)
        self.assertIsNone(Category.objects.get(slug="other").parent)

    def test_import_duplicate_existing_categories(self):
        # Slugs aren't unique
        Category.objects.create(title="Duplicate", slug="duplicate")
        Category.objects.create(title="Duplicate", slug="duplicate")
        categories = [{"id": 7, "title": "Duplicate", "slug": "duplicate"}]
        buf = self.export_zip({"first.txt": {"categories": [7]}}, categories)

        self.assertEqual(import_zipfile(None, False, buf), 1)
        self.assertEqual(self.category_slugs("first.txt"), ["duplicate"])
        self.assertEqual(Category.objects.count(), 2)


class MediaLibraryActionPermissionsTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("viewer", is_staff=True)
        self.user.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="medialibrary", codename="view_mediafile"
            )
        )
        self.client.force_login(self.user)

        self.category = Category.objects.create(title="Category", slug="category")
        self.mediafile = MediaFile.objects.create(file="somefile.jpg")

    def test_actions_not_offered(self):
        response = self.client.get("/admin/medialibrary/mediafile/")
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "assign_category")
        self.assertNotContains(response, "save_as_zipfile")

    def test_assign_category_refused(self):
        self.client.post(
            "/admin/medialibrary/mediafile/",
            {
                "action": "assign_category",
                "_selected_action": [self.mediafile.pk],
                "index": 0,
                "category": self.category.pk,
                "apply": 1,
            },
        )
        self.assertFalse(self.mediafile.categories.exists())


class MediaLibraryBulkUploadPermissionsTest(TestCase):
    def setUp(self):
        self.media_root = tempfile.mkdtemp()
        media_root = override_settings(MEDIA_ROOT=self.media_root)
        media_root.enable()
        self.addCleanup(media_root.disable)
        self.addCleanup(shutil.rmtree, self.media_root)

        self.user = User.objects.create_user("uploader", is_staff=True)
        self.user.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="medialibrary", codename="add_mediafile"
            )
        )
        self.client.force_login(self.user)

    def zipfile_with(self, content):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("dir/a.txt", content)
        buf.seek(0)
        buf.name = "upload.zip"
        return buf

    def upload(self, content, **data):
        buf = self.zipfile_with(content)
        return self.client.post(
            "/admin/medialibrary/mediafile/mediafile-bulk-upload/",
            {"data": buf, **data},
        )

    def test_overwrite_requires_change_and_delete_permissions(self):
        import_zipfile(None, True, self.zipfile_with("original"))
        mediafile = MediaFile.objects.get()

        self.upload("replaced", overwrite="on")
        self.assertEqual(MediaFile.objects.get(), mediafile)
        with mediafile.file.open("rb") as f:
            self.assertEqual(f.read(), b"original")

        # Importing without overwriting still works
        self.upload("new")
        self.assertEqual(MediaFile.objects.count(), 2)

        self.user.user_permissions.add(
            *Permission.objects.filter(
                content_type__app_label="medialibrary",
                codename__in=["change_mediafile", "delete_mediafile"],
            )
        )
        self.upload("replaced", overwrite="on")
        with MediaFile.objects.get(file="dir/a.txt").file.open("rb") as f:
            self.assertEqual(f.read(), b"replaced")

    def test_overwrite_keeps_media_files_hidden_by_get_queryset(self):
        import_zipfile(None, True, self.zipfile_with("original"))
        hidden = MediaFile.objects.get()
        self.user.user_permissions.add(
            *Permission.objects.filter(
                content_type__app_label="medialibrary",
                codename__in=["change_mediafile", "delete_mediafile"],
            )
        )
        model_admin = admin.site._registry[MediaFile]
        get_queryset = model_admin.get_queryset
        with mock.patch.object(
            model_admin,
            "get_queryset",
            lambda request: get_queryset(request).exclude(pk=hidden.pk),
        ):
            self.upload("replaced", overwrite="on")

        hidden.refresh_from_db()
        self.assertEqual(hidden.file.name, "dir/a.txt")
        with hidden.file.open("rb") as f:
            self.assertEqual(f.read(), b"original")
        # The entry has been imported as a new media file instead
        new = MediaFile.objects.exclude(pk=hidden.pk).get()
        self.assertNotEqual(new.file.name, "dir/a.txt")
        with new.file.open("rb") as f:
            self.assertEqual(f.read(), b"replaced")

    def test_creating_categories_requires_permission(self):
        Category.objects.create(title="Existing", slug="existing")

        def upload_export(name):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.comment = json.dumps(
                    {
                        "export_magic": export_magic,
                        "categories": [
                            {"id": 1, "title": "Existing", "slug": "existing"},
                            {"id": 2, "title": "New", "slug": "new"},
                        ],
                    }
                ).encode()
                info = zipfile.ZipInfo(name)
                info.comment = json.dumps({"categories": [1, 2]}).encode()
                z.writestr(info, "content")
            buf.seek(0)
            buf.name = "export.zip"
            self.client.post(
                "/admin/medialibrary/mediafile/mediafile-bulk-upload/",
                {"data": buf},
            )
            return sorted(
                MediaFile.objects.get(file__endswith=name).categories.values_list(
                    "slug", flat=True
                )
            )

        # Existing categories are assigned, missing ones aren't created
        self.assertEqual(upload_export("first.txt"), ["existing"])
        self.assertFalse(Category.objects.filter(slug="new").exists())

        self.user.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="medialibrary", codename="add_category"
            )
        )
        self.user = User.objects.get(pk=self.user.pk)  # Drop the permission cache
        self.client.force_login(self.user)
        self.assertEqual(upload_export("second.txt"), ["existing", "new"])

    def test_import_errors(self):
        def message(response):
            # Unread messages of earlier requests are still there, too
            return [str(m) for m in response.wsgi_request._messages][-1]

        response = self.client.post(
            "/admin/medialibrary/mediafile/mediafile-bulk-upload/",
            {"data": io.BytesIO(b"not a zip file")},
        )
        self.assertEqual(message(response), "ZIP import failed: File is not a zip file")

        for category, expected in [
            ("abc", "ZIP import failed: invalid literal for int() with base 10: 'abc'"),
            ("42", "ZIP import failed: Unknown category."),
        ]:
            response = self.upload("content", category=category)
            self.assertEqual(message(response), expected)
        self.assertFalse(MediaFile.objects.exists())

        with (
            mock.patch(
                "feincms.module.medialibrary.modeladmins.import_zipfile",
                side_effect=RuntimeError("bug"),
            ),
            self.assertRaises(RuntimeError),
        ):
            self.upload("content")


class MediaLibraryHiddenCategoriesTest(TestCase):
    def setUp(self):
        self.media_root = tempfile.mkdtemp()
        media_root = override_settings(MEDIA_ROOT=self.media_root)
        media_root.enable()
        self.addCleanup(media_root.disable)
        self.addCleanup(shutil.rmtree, self.media_root)

        self.client.force_login(
            User.objects.create_superuser("admin", "admin@example.com", "pw")
        )
        self.visible = Category.objects.create(title="Visible", slug="visible")
        self.hidden = Category.objects.create(title="Hidden", slug="hidden")
        self.mediafile = MediaFile.objects.create(file="somefile.txt")
        self.mediafile.categories.set([self.visible, self.hidden])

        category_admin = admin.site._registry[Category]
        get_queryset = category_admin.get_queryset
        hide = mock.patch.object(
            category_admin,
            "get_queryset",
            lambda request: get_queryset(request).exclude(pk=self.hidden.pk),
        )
        hide.start()
        self.addCleanup(hide.stop)

    def test_bulk_upload(self):
        for category, expected in [(self.hidden, 0), (self.visible, 1)]:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr(f"{category.slug}.txt", "content")
            buf.seek(0)
            buf.name = "upload.zip"
            self.client.post(
                "/admin/medialibrary/mediafile/mediafile-bulk-upload/",
                {"data": buf, "category": category.pk},
            )
            self.assertEqual(
                MediaFile.objects.filter(file__endswith=f"{category.slug}.txt").count(),
                expected,
            )

    def test_changelist(self):
        response = self.client.get("/admin/medialibrary/mediafile/")
        self.assertEqual(list(response.context["categories"]), [self.visible])
        (spec,) = [
            spec
            for spec in response.context["cl"].filter_specs
            if isinstance(spec, CategoryFieldListFilter)
        ]
        self.assertEqual([pk for pk, title in spec.lookup_choices], [self.visible.pk])

    def test_assign_category(self):
        other = MediaFile.objects.create(file="other.txt")
        for category in [self.hidden, self.visible]:
            self.client.post(
                "/admin/medialibrary/mediafile/",
                {
                    "action": "assign_category",
                    "_selected_action": [other.pk],
                    "index": 0,
                    "category": category.pk,
                    "apply": 1,
                },
            )
        self.assertEqual(list(other.categories.all()), [self.visible])


class MediaFileOverwriteTest(TestCase):
    def test_overwrite_after_reconfigure(self):
        field = MediaFile._meta.get_field("file")
        upload_to = field.upload_to
        self.addCleanup(setattr, field, "upload_to", upload_to)
        self.addCleanup(field.__dict__.pop, "generate_filename", None)

        mediafile = MediaFile.objects.create(file="somefile.jpg")
        mediafile.original_name = "original.jpg"
        with mock.patch.object(feincms_settings, "FEINCMS_MEDIAFILE_OVERWRITE", True):
            MediaFileAdminForm(instance=mediafile)
            self.assertEqual(
                field.generate_filename(mediafile, "new.jpg"), "original.jpg"
            )

            MediaFile.reconfigure(upload_to=lambda instance, filename: filename)
            MediaFileAdminForm(instance=mediafile)
            self.assertEqual(
                field.generate_filename(mediafile, "new.jpg"), "original.jpg"
            )
