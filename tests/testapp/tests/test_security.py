from django.contrib.auth.models import User
from django.contrib.sites.models import Site
from django.test import TestCase

from feincms.module.medialibrary.models import Category, MediaFile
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
