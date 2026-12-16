import io
import json
import os
import shutil
import tempfile
import zipfile

from django.contrib.auth.models import Permission, User
from django.contrib.sites.models import Site
from django.test import TestCase, override_settings

from feincms import settings as feincms_settings
from feincms.module.medialibrary.models import Category, MediaFile
from feincms.module.medialibrary.zip import (
    _write_export,
    export_magic,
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
        name = response["Location"].rsplit("/", 1)[-1]
        # Not guessable: the name ends in about 129 random bits
        self.assertRegex(name, r"^export_[\w-]+_\d{8}_[a-z0-9]{25}\.zip$")

        with zipfile.ZipFile(os.path.join(self.media_root, name)) as z:
            self.assertEqual(z.namelist(), [mediafile.file.name])
            self.assertEqual(z.read(mediafile.file.name), b"content")
            self.assertEqual(json.loads(z.comment)["categories"][0]["slug"], "category")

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
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.comment = json.dumps({"export_magic": export_magic}).encode()
            info = zipfile.ZipInfo("first.txt")
            info.comment = json.dumps(
                {"translations": [{"lang": "en", "caption": "Caption"}]}
            ).encode()
            z.writestr(info, "content")
        buf.seek(0)

        self.assertEqual(import_zipfile(None, False, buf), 1)
        translation = MediaFile.objects.get().translations.get()
        self.assertEqual(
            (translation.caption, translation.description), ("Caption", "")
        )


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
