# ------------------------------------------------------------------------
# ------------------------------------------------------------------------


import os
from datetime import datetime, timedelta
from unittest import mock

from django import forms, template
from django.conf import settings
from django.contrib import admin
from django.contrib.auth.models import AnonymousUser, Permission, User
from django.contrib.contenttypes.models import ContentType
from django.contrib.sites.models import Site
from django.core.cache import cache
from django.db import models
from django.http import Http404, HttpResponseBadRequest
from django.template import TemplateDoesNotExist
from django.template.defaultfilters import slugify
from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone, translation
from django.utils.encoding import force_str
from django.utils.safestring import mark_safe
from mptt.exceptions import InvalidMove

from feincms import settings as feincms_settings
from feincms.admin.filters import ParentFieldListFilter
from feincms.content.application.models import ApplicationContent, app_reverse
from feincms.contents import RawContent
from feincms.context_processors import add_page_if_missing
from feincms.models import ContentProxy
from feincms.module.medialibrary.models import Category, MediaFile
from feincms.module.page.extensions.navigation import PagePretender
from feincms.module.page.models import Page
from feincms.shortcuts import render_to_response_best_match
from feincms.templatetags import feincms_page_tags
from feincms.translations import short_language_code
from feincms.utils import copy_model_instance

from .test_stuff import Empty


# ------------------------------------------------------------------------
class CustomPage(Page):
    """
    Stand-in for a project's own page model (``FEINCMS_DEFAULT_PAGE_MODEL``).
    A proxy model, so it needs neither a table nor a migration.
    """

    class Meta:
        app_label = "testapp"
        proxy = True


class PagesTestCase(TestCase):
    def setUp(self):
        u = User(username="test", is_active=True, is_staff=True, is_superuser=True)
        u.set_password("test")
        u.save()

        self.site_1 = Site.objects.all()[0]

        Page.register_templates(
            {
                "key": "base",
                "title": "Standard template",
                "path": "feincms_base.html",
                "regions": (
                    ("main", "Main content area"),
                    ("sidebar", "Sidebar", "inherited"),
                ),
            },
            {
                "key": "theother",
                "title": "This actually exists",
                "path": "base.html",
                "regions": (
                    ("main", "Main content area"),
                    ("sidebar", "Sidebar", "inherited"),
                ),
            },
        )

    def login(self):
        self.assertTrue(self.client.login(username="test", password="test"))

    def create_page_through_admin(
        self, title="Test page", parent="", query="", path="add/", **kwargs
    ):
        dic = {
            "title": title,
            "slug": kwargs.get("slug", slugify(title)),
            "parent": parent,
            "template_key": "base",
            "publication_date_0": "2009-01-01",
            "publication_date_1": "00:00:00",
            "initial-publication_date_0": "2009-01-01",
            "initial-publication_date_1": "00:00:00",
            "language": "en",
            "navigation_group": "default",
            "site": self.site_1.id,
            "rawcontent_set-TOTAL_FORMS": 0,
            "rawcontent_set-INITIAL_FORMS": 0,
            "rawcontent_set-MAX_NUM_FORMS": 10,
            "mediafilecontent_set-TOTAL_FORMS": 0,
            "mediafilecontent_set-INITIAL_FORMS": 0,
            "mediafilecontent_set-MAX_NUM_FORMS": 10,
            "imagecontent_set-TOTAL_FORMS": 0,
            "imagecontent_set-INITIAL_FORMS": 0,
            "imagecontent_set-MAX_NUM_FORMS": 10,
            "contactformcontent_set-TOTAL_FORMS": 0,
            "contactformcontent_set-INITIAL_FORMS": 0,
            "contactformcontent_set-MAX_NUM_FORMS": 10,
            "filecontent_set-TOTAL_FORMS": 0,
            "filecontent_set-INITIAL_FORMS": 0,
            "filecontent_set-MAX_NUM_FORMS": 10,
            "templatecontent_set-TOTAL_FORMS": 0,
            "templatecontent_set-INITIAL_FORMS": 0,
            "templatecontent_set-MAX_NUM_FORMS": 10,
            "applicationcontent_set-TOTAL_FORMS": 0,
            "applicationcontent_set-INITIAL_FORMS": 0,
            "applicationcontent_set-MAX_NUM_FORMS": 10,
            "categoriescontent_set-TOTAL_FORMS": 0,
            "categoriescontent_set-INITIAL_FORMS": 0,
            "categoriescontent_set-MAX_NUM_FORMS": 10,
            "sectioncontent_set-TOTAL_FORMS": 0,
            "sectioncontent_set-INITIAL_FORMS": 0,
            "sectioncontent_set-MAX_NUM_FORMS": 10,
        }
        dic.update(kwargs)
        return self.client.post("/admin/page/page/" + path + query, dic)

    def create_default_page_set_through_admin(self):
        self.login()
        self.create_page_through_admin()
        return self.create_page_through_admin("Test child page", 1)

    def create_page(self, title="Test page", parent=None, **kwargs):
        defaults = {
            "template_key": "base",
            "site": self.site_1,
            "in_navigation": False,
            "active": False,
            "navigation_group": "default",
            "publication_date": timezone.now() - timedelta(days=1),
        }
        defaults.update(kwargs)
        return Page.objects.create(
            title=title,
            slug=kwargs.get("slug", slugify(title)),
            parent=parent,
            **defaults,
        )

    def create_default_page_set(self):
        self.create_page("Test child page", parent=self.create_page())

    def is_published(self, url, should_be=True):
        try:
            self.client.get(url)
        except TemplateDoesNotExist as e:
            if should_be:
                if e.args != ("feincms_base.html",):
                    raise
            else:
                if e.args != ("404.html",):
                    raise

    def test_01_tree_editor(self):
        self.login()
        self.assertEqual(self.client.get("/admin/page/page/").status_code, 200)

        self.assertRedirects(
            self.client.get("/admin/page/page/?anything=anything"),
            "/admin/page/page/?e=1",
        )

    def test_02_add_page(self):
        self.login()
        self.assertRedirects(
            self.create_page_through_admin(title="Test page " * 10, slug="test-page"),
            "/admin/page/page/",
        )
        self.assertEqual(Page.objects.count(), 1)
        self.assertContains(self.client.get("/admin/page/page/"), "…")

    def test_03_item_editor(self):
        self.login()
        self.assertRedirects(
            self.create_page_through_admin(_continue=1),
            reverse("admin:page_page_change", args=(1,)),
        )
        self.assertEqual(
            self.client.get(reverse("admin:page_page_change", args=(1,))).status_code,
            200,
        )
        self.is_published(
            reverse("admin:page_page_change", args=(42,)), should_be=False
        )

    def test_03_add_another(self):
        self.login()
        self.assertRedirects(
            self.create_page_through_admin(_addanother=1), "/admin/page/page/add/"
        )

    def test_03_add_without_template_key(self):
        self.login()
        response = self.client.post("/admin/page/page/add/", {"title": "Test page"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("template_key", response.context["adminform"].form.errors)

    def test_04_add_child(self):
        response = self.create_default_page_set_through_admin()
        self.assertRedirects(response, "/admin/page/page/")
        self.assertEqual(Page.objects.count(), 2)

        page = Page.objects.get(pk=2)
        self.assertEqual(page.get_absolute_url(), "/test-page/test-child-page/")

        page.active = True
        page.in_navigation = True
        page.save()

        # page2 inherited the inactive flag from the toplevel page
        self.assertContains(self.client.get("/admin/page/page/"), "inherited")

        page1 = Page.objects.get(pk=1)
        page1.active = True
        page1.save()

        content = self.client.get("/admin/page/page/").content.decode("utf-8")
        self.assertEqual(len(content.split('checked="checked"')), 4)

    def test_05_override_url(self):
        self.create_default_page_set()

        page = Page.objects.get(pk=1)
        page.override_url = "/something/"
        page.save()

        page2 = Page.objects.get(pk=2)
        self.assertEqual(page2.get_absolute_url(), "/something/test-child-page/")

        page.override_url = "/"
        page.save()
        page2 = Page.objects.get(pk=2)
        self.assertEqual(page2.get_absolute_url(), "/test-child-page/")

        self.is_published("/", False)
        page.active = True
        page.template_key = "theother"
        page.save()
        self.is_published("/", True)

    def test_06_tree_editor_save(self):
        self.create_default_page_set()

        page1 = Page.objects.get(pk=1)
        page2 = Page.objects.get(pk=2)

        page3 = Page.objects.create(title="page3", slug="page3", parent=page2)
        page4 = Page.objects.create(title="page4", slug="page4", parent=page1)
        page5 = Page.objects.create(title="page5", slug="page5", parent=None)

        self.assertEqual(page3.get_absolute_url(), "/test-page/test-child-page/page3/")
        self.assertEqual(page4.get_absolute_url(), "/test-page/page4/")
        self.assertEqual(page5.get_absolute_url(), "/page5/")

        self.login()
        self.client.post(
            "/admin/page/page/",
            {
                "cmd": "move_node",
                "position": "last-child",
                "cut_item": "1",
                "pasted_on": "5",
            },
            headers={"x-requested-with": "XMLHttpRequest"},
        )

        self.assertEqual(Page.objects.get(pk=1).get_absolute_url(), "/page5/test-page/")
        self.assertEqual(Page.objects.get(pk=5).get_absolute_url(), "/page5/")
        self.assertEqual(
            Page.objects.get(pk=3).get_absolute_url(),
            "/page5/test-page/test-child-page/page3/",
        )

    def test_06_tree_editor_move_permissions(self):
        self.create_default_page_set()
        page3 = Page.objects.create(title="page3", slug="page3", parent=None)
        Page.objects.create(title="page4", slug="page4", parent=page3)
        self.login()

        def move(**data):
            return self.client.post(
                "/admin/page/page/",
                {"cmd": "move_node", **data},
                headers={"x-requested-with": "XMLHttpRequest"},
            )

        from feincms.module.page.modeladmins import PageAdmin

        has_change_permission = PageAdmin.has_change_permission

        def deny_page3(self, request, obj=None):
            if obj is not None and obj.pk == page3.pk:
                return False
            return has_change_permission(self, request, obj)

        with mock.patch.object(PageAdmin, "has_change_permission", deny_page3):
            response = move(position="last-child", cut_item="1", pasted_on="3")
            self.assertContains(response, "FAIL")
            self.assertIsNone(Page.objects.get(pk=1).parent)

            # Moving next to page3 doesn't need the permission to change it,
            # moving next to its child does
            response = move(position="right", cut_item="2", pasted_on="3")
            self.assertContains(response, "OK")
            self.assertIsNone(Page.objects.get(pk=2).parent)
            response = move(position="left", cut_item="2", pasted_on="4")
            self.assertContains(response, "FAIL")
            self.assertIsNone(Page.objects.get(pk=2).parent)

        self.assertContains(
            move(position="last-child", cut_item="1", pasted_on="42"), "FAIL"
        )
        self.assertContains(
            move(position="last-child", cut_item="abc", pasted_on="1"), "FAIL"
        )
        self.assertContains(move(position="up", cut_item="1", pasted_on="3"), "FAIL")

    def test_tree_editor_list_display(self):
        from feincms.admin.tree_editor import TreeEditor
        from testapp.models import Category as TreeCategory

        def list_display(*columns):
            attrs = {"list_display": columns} if columns else {}
            cls = type("CategoryAdmin", (TreeEditor,), attrs)
            return cls(TreeCategory, admin.site).list_display

        # django-mptt's default
        self.assertEqual(list_display(), ["tree_actions", "indented_short_title"])
        # django-mptt's title is replaced in place, extension columns are kept
        self.assertEqual(
            list_display("tree_actions", "indented_title", "language", "active"),
            ["tree_actions", "indented_short_title", "language", "active"],
        )
        self.assertEqual(
            list_display("__str__", "language"),
            ["tree_actions", "indented_short_title", "language"],
        )
        self.assertEqual(
            list_display("action_checkbox", "__str__", "language"),
            ["action_checkbox", "tree_actions", "indented_short_title", "language"],
        )
        self.assertEqual(
            list_display("language", "indented_short_title", "indented_title"),
            ["language", "tree_actions", "indented_short_title"],
        )

    def test_tree_editor_move_saves_pages_hidden_by_default_manager(self):
        p1 = self.create_page("p1")
        p2 = self.create_page("p2")
        child = self.create_page("c", parent=p1)

        class HidingManager(type(Page.objects)):
            def get_queryset(self):
                return super().get_queryset().exclude(pk__in=[child.pk, p2.pk])

        manager = HidingManager()
        manager.model = Page
        saved = []
        save = Page.save

        def record_save(page, *args, **kwargs):
            saved.append(page.pk)
            return save(page, *args, **kwargs)

        model_admin = admin.site._registry[Page]
        with (
            mock.patch.object(Page._meta, "default_manager", manager),
            mock.patch.object(Page, "save", record_save),
        ):
            model_admin.move_node(None, child, p2, "last-child")

        # django-mptt saves the moved page, the tree editor saves both again
        self.assertEqual(sorted(saved), sorted([child.pk, child.pk, p2.pk]))
        child.refresh_from_db()
        self.assertEqual(child._cached_url, "/p2/c/")

    def test_best_match_for_path_below_inactive_page(self):
        root = self.create_page("Root", override_url="/", active=True)
        a = self.create_page("a", parent=root, active=False)
        self.create_page("b", parent=a, active=True)

        self.assertEqual(Page.objects.best_match_for_path("/a/b/c/"), root)

    def test_render_level_guard(self):
        self.create_default_page_set()
        page = Page.objects.get(pk=1)
        page.rawcontent_set.create(region="main", ordering=0, text="Hello")
        request = Empty()
        request.feincms_render_level = 11

        context = template.Context({"feincms_page": page, "request": request})
        with self.assertLogs("feincms", "ERROR"):
            self.assertEqual(
                template.Template(
                    "{% load feincms_tags %}"
                    "{% feincms_render_region feincms_page 'main' request %}"
                    "{% feincms_render_content feincms_page.content.main.0 request %}"
                ).render(context),
                "",
            )

    def test_render_to_response_best_match(self):
        self.create_default_page_set()
        Page.objects.update(active=True)
        request = Empty()
        request.path_info = "/test-page/test-child-page/something/"

        with mock.patch("feincms.shortcuts.render") as render:
            render_to_response_best_match(request, "fragment.html", {"a": 1})
        render.assert_called_once_with(
            request,
            "fragment.html",
            {"a": 1, "feincms_page": Page.objects.get(slug="test-child-page")},
        )

    def test_section_content(self):
        from feincms.content.section.models import SectionContent

        self.create_default_page_set()
        page = Page.objects.get(pk=1)
        Page.content_type_for(SectionContent).objects.create(
            parent=page,
            region="main",
            ordering=0,
            title="Section",
            richtext="  <p>Hi</p>  ",
        )

        page = Page.objects.get(pk=1)
        # The cleanse callable ran
        self.assertEqual(page.content.main[0].richtext, "<p>Hi</p>")
        self.assertEqual(
            [content.render() for content in page.content.main],
            [
                (
                    [
                        "content/section/nomedia_default.html",
                        "content/section/nomedia.html",
                        "content/section/default.html",
                        "content/section/default.html",
                    ],
                    {"content": page.content.main[0]},
                )
            ],
        )

    def test_enforce_leaf(self):
        leaf = self.create_page("Leaf", template_key="leaf", active=True)
        below = self.create_page("Below", parent=leaf, active=True)
        other = self.create_page("Other", active=True)
        self.login()

        error = "This page does not allow attachment of child pages"
        for kwargs in [
            {"active": "1"},
            {"active": "1", "override_url": "/somewhere/"},
            {},  # inactive
        ]:
            response = self.create_page_through_admin("New", parent=leaf.pk, **kwargs)
            self.assertContains(response, error)
        self.assertFalse(Page.objects.filter(title="New").exists())

        # Pages below a leaf page can still be edited
        response = self.create_page_through_admin(
            "Below",
            parent=leaf.pk,
            active="1",
            override_url="/below/",
            path=f"{below.pk}/change/",
        )
        self.assertRedirects(response, "/admin/page/page/")

        # ... but not moved below one
        response = self.create_page_through_admin(
            "Other", parent=leaf.pk, active="1", path=f"{other.pk}/change/"
        )
        self.assertContains(response, error)

        def move(**data):
            return self.client.post(
                "/admin/page/page/",
                {"cmd": "move_node", **data},
                headers={"x-requested-with": "XMLHttpRequest"},
            )

        response = move(position="last-child", cut_item=other.pk, pasted_on=leaf.pk)
        self.assertContains(response, "FAIL")
        response = move(position="left", cut_item=other.pk, pasted_on=below.pk)
        self.assertContains(response, "FAIL")
        self.assertIsNone(Page.objects.get(pk=other.pk).parent)

        # Reordering below the leaf page is allowed
        second = self.create_page("Second", parent=leaf, active=True)
        response = move(position="left", cut_item=second.pk, pasted_on=below.pk)
        self.assertContains(response, "OK")

    def test_06_tree_editor_changelist(self):
        self.create_default_page_set()
        self.login()

        from feincms.module.page.modeladmins import PageAdmin

        has_change_permission = PageAdmin.has_change_permission

        def deny_page1(self, request, obj=None):
            if obj is not None and obj.pk == 1:
                return False
            return has_change_permission(self, request, obj)

        with mock.patch.object(PageAdmin, "has_change_permission", deny_page1):
            response = self.client.get("/admin/page/page/")

        self.assertContains(response, "mptt/draggable-admin.js")
        self.assertContains(response, "feincms/tree_editor.js")
        self.assertContains(response, 'class="drag-handle"', 1)
        self.assertContains(response, '<div class="tree-node" data-pk="1"')
        self.assertContains(response, 'class="tree-item not-editable"', 1)

    def test_07_tree_editor_toggle_boolean(self):
        self.create_default_page_set()

        self.assertEqual(Page.objects.get(pk=1).in_navigation, False)

        self.login()
        self.assertContains(
            self.client.post(
                "/admin/page/page/",
                {"cmd": "toggle_boolean", "item_id": 1, "attr": "in_navigation"},
                headers={"x-requested-with": "XMLHttpRequest"},
            ),
            r"checked=\"checked\"",
        )
        self.assertEqual(Page.objects.get(pk=1).in_navigation, True)
        self.assertNotContains(
            self.client.post(
                "/admin/page/page/",
                {"cmd": "toggle_boolean", "item_id": 1, "attr": "in_navigation"},
                headers={"x-requested-with": "XMLHttpRequest"},
            ),
            'checked="checked"',
        )
        self.assertEqual(Page.objects.get(pk=1).in_navigation, False)

        # The parameter used to be called __cmd
        self.client.post(
            "/admin/page/page/",
            {"__cmd": "toggle_boolean", "item_id": 1, "attr": "in_navigation"},
        )
        self.assertEqual(Page.objects.get(pk=1).in_navigation, True)

        self.assertTrue(
            isinstance(
                self.client.post(
                    "/admin/page/page/",
                    {"cmd": "toggle_boolean", "item_id": 1, "attr": "notexists"},
                    headers={"x-requested-with": "XMLHttpRequest"},
                ),
                HttpResponseBadRequest,
            )
        )

    def test_07_tree_editor_toggle_boolean_hidden(self):
        self.create_default_page_set()
        self.login()

        # Pages hidden by the admin's queryset can't be toggled
        # Extensions wrap the instance's get_queryset
        modeladmin = admin.site._registry[Page]
        get_queryset = modeladmin.get_queryset
        with mock.patch.object(
            modeladmin,
            "get_queryset",
            lambda request: get_queryset(request).exclude(pk=1),
        ):
            response = self.client.post(
                "/admin/page/page/",
                {"cmd": "toggle_boolean", "item_id": 1, "attr": "in_navigation"},
                headers={"x-requested-with": "XMLHttpRequest"},
            )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(Page.objects.get(pk=1).in_navigation, False)

    def test_07_tree_editor_invalid_ajax(self):
        self.login()
        self.assertContains(
            self.client.post(
                "/admin/page/page/",
                {"cmd": "notexists"},
                headers={"x-requested-with": "XMLHttpRequest"},
            ),
            "Oops. AJAX request not understood.",
            status_code=400,
        )

    def test_08_publishing(self):
        self.create_default_page_set()

        page = Page.objects.get(pk=1)
        page2 = Page.objects.get(pk=2)
        self.is_published(page.get_absolute_url(), should_be=False)
        self.is_published(page2.get_absolute_url(), should_be=False)

        page.active = True
        page.save()
        page2.active = True
        page2.save()
        self.is_published(page.get_absolute_url(), should_be=True)
        self.is_published(page2.get_absolute_url(), should_be=True)

        old_publication = page.publication_date
        page.publication_date = timezone.now() + timedelta(days=1)
        page.save()
        self.is_published(page.get_absolute_url(), should_be=False)

        # Should be not accessible because of its parent's inactivity
        self.is_published(page2.get_absolute_url(), should_be=False)

        page.publication_date = old_publication
        page.publication_end_date = timezone.now() - timedelta(days=1)
        page.save()
        self.is_published(page.get_absolute_url(), should_be=False)

        # Should be not accessible because of its parent's inactivity
        self.is_published(page2.get_absolute_url(), should_be=False)

        page.publication_end_date = timezone.now() + timedelta(days=1)
        page.save()
        self.is_published(page.get_absolute_url(), should_be=True)
        self.is_published(page2.get_absolute_url(), should_be=True)

    def create_page_through_admincontent(self, page, **kwargs):
        data = {
            "title": page.title,
            "slug": page.slug,
            # 'parent': page.parent_id,  # this field is excluded from the form
            "template_key": page.template_key,
            "publication_date_0": "2009-01-01",
            "publication_date_1": "00:00:00",
            "initial-publication_date_0": "2009-01-01",
            "initial-publication_date_1": "00:00:00",
            "language": "en",
            "navigation_group": "default",
            "site": self.site_1.id,
            "rawcontent_set-TOTAL_FORMS": 1,
            "rawcontent_set-INITIAL_FORMS": 0,
            "rawcontent_set-MAX_NUM_FORMS": 10,
            "rawcontent_set-0-parent": 1,
            "rawcontent_set-0-region": "main",
            "rawcontent_set-0-ordering": 0,
            "rawcontent_set-0-text": "This is some example content",
            "mediafilecontent_set-TOTAL_FORMS": 1,
            "mediafilecontent_set-INITIAL_FORMS": 0,
            "mediafilecontent_set-MAX_NUM_FORMS": 10,
            "mediafilecontent_set-0-parent": 1,
            "mediafilecontent_set-0-type": "default",
            "templatecontent_set-TOTAL_FORMS": 1,
            "templatecontent_set-INITIAL_FORMS": 0,
            "templatecontent_set-MAX_NUM_FORMS": 10,
            "applicationcontent_set-TOTAL_FORMS": 1,
            "applicationcontent_set-INITIAL_FORMS": 0,
            "applicationcontent_set-MAX_NUM_FORMS": 10,
            "categoriescontent_set-TOTAL_FORMS": 0,
            "categoriescontent_set-INITIAL_FORMS": 0,
            "categoriescontent_set-MAX_NUM_FORMS": 10,
            "sectioncontent_set-TOTAL_FORMS": 0,
            "sectioncontent_set-INITIAL_FORMS": 0,
            "sectioncontent_set-MAX_NUM_FORMS": 10,
        }
        data.update(kwargs)

        return self.client.post(
            reverse("admin:page_page_change", args=(page.pk,)), data
        )

    def test_09_pagecontent(self):
        self.create_default_page_set()

        page = Page.objects.get(pk=1)
        self.login()
        response = self.create_page_through_admincontent(page)
        self.assertRedirects(response, "/admin/page/page/")
        self.assertEqual(page.content.main[0].__class__.__name__, "RawContent")

        page2 = Page.objects.get(pk=2)
        page2.symlinked_page = page

        # Test that all_of_type works correctly even before accessing
        # other content methods
        self.assertEqual(len(page2.content.all_of_type(RawContent)), 1)

        self.assertEqual(page2.content.main[0].__class__.__name__, "RawContent")
        self.assertEqual(
            force_str(page2.content.main[0]),
            "RawContent<pk=1, parent=Page<pk=1, Test page>, region=main, ordering=0>",
        )

        self.assertEqual(len(page2.content.main), 1)
        self.assertEqual(len(page2.content.sidebar), 0)
        self.assertEqual(len(page2.content.nonexistant_region), 0)

        self.assertTrue(isinstance(page2.content.media, forms.Media))

        self.assertEqual(len(page2.content.all_of_type(RawContent)), 1)

    def test_10_mediafile_and_imagecontent(self):
        self.create_default_page_set()
        self.login()

        page = Page.objects.get(pk=1)
        self.create_page_through_admincontent(page)

        category = Category.objects.create(title="Category", parent=None)
        category2 = Category.objects.create(title="Something", parent=category)

        self.assertEqual(force_str(category2), "Category - Something")
        self.assertEqual(force_str(category), "Category")

        mediafile = MediaFile.objects.create(file="somefile.jpg")
        mediafile.categories.set([category])
        page.mediafilecontent_set.create(
            mediafile=mediafile, region="main", type="default", ordering=1
        )

        self.assertEqual(force_str(mediafile), "somefile.jpg")

        mediafile.translations.create(
            caption="something", language_code=f"{short_language_code()}-ha"
        )
        mediafile.purge_translation_cache()

        self.assertTrue("something" in force_str(mediafile))

        mf = page.content.main[1].mediafile

        self.assertEqual(mf.translation.caption, "something")
        self.assertEqual(mf.translation.short_language_code(), short_language_code())
        self.assertNotEqual(mf.get_absolute_url(), "")
        self.assertEqual(force_str(mf), "something")
        self.assertTrue(mf.type == "image")

        self.assertEqual(MediaFile.objects.only_language("de").count(), 0)
        self.assertEqual(MediaFile.objects.only_language("en").count(), 0)
        self.assertEqual(
            MediaFile.objects.only_language(
                lambda: f"{short_language_code()}-ha"
            ).count(),
            1,
        )

        self.assertTrue(f"{short_language_code()}-ha" in mf.available_translations)

        # this should not raise
        self.client.get(reverse("admin:page_page_change", args=(1,)))

        page.mediafilecontent_set.update(mediafile=3)  # WTF is this?
        # this should not raise
        self.client.get("/admin/page/page/1/")
        page.mediafilecontent_set.update(mediafile=mf.id)  # Revert changes

        field = MediaFile._meta.get_field("file")
        old = (field.upload_to, field.storage, field.generate_filename)
        from django.core.files.storage import FileSystemStorage

        MediaFile.reconfigure(
            upload_to=lambda: "anywhere",
            storage=FileSystemStorage(location="/wha/", base_url="/whe/"),
        )
        mediafile = MediaFile.objects.get(pk=1)
        self.assertEqual(mediafile.file.url, "/whe/somefile.jpg")

        # restore settings
        (field.upload_to, field.storage, field.generate_filename) = old

        mediafile = MediaFile.objects.get(pk=1)
        self.assertEqual(mediafile.file.url, "/media/somefile.jpg")

    def test_11_translations(self):
        self.create_default_page_set()

        page1 = Page.objects.get(pk=1)
        self.assertEqual(len(page1.available_translations()), 0)

        page1 = Page.objects.get(pk=1)
        page2 = Page.objects.get(pk=2)

        page1.active = True
        page1.save()

        page2.active = True
        page2.language = "de"
        page2.save()

        self.assertEqual(len(page2.available_translations()), 0)

        page2.translation_of = page1
        page2.save()

        self.assertEqual(len(page2.available_translations()), 1)
        self.assertEqual(len(page1.available_translations()), 1)

        self.assertEqual(page1, page1.original_translation)
        self.assertEqual(page1, page2.original_translation)

    def test_12_titles(self):
        self.create_default_page_set()

        page = Page.objects.get(pk=1)

        self.assertEqual(page.page_title, page.title)
        self.assertEqual(page.content_title, page.title)

        page._content_title = "Something\nawful"
        page._page_title = "Hello world"
        page.save()

        self.assertEqual(page.page_title, "Hello world")
        self.assertEqual(page.content_title, "Something")
        self.assertEqual(page.content_subtitle, "awful")

        page._content_title = "Only one line"
        self.assertEqual(page.content_title, "Only one line")
        self.assertEqual(page.content_subtitle, "")

        page._content_title = ""
        self.assertEqual(page.content_title, page.title)
        self.assertEqual(page.content_subtitle, "")

    def test_13_inheritance_and_ct_tracker(self):
        self.create_default_page_set()

        page = Page.objects.get(pk=1)
        page.rawcontent_set.create(region="sidebar", ordering=0, text="Something")
        page.rawcontent_set.create(region="main", ordering=0, text="Anything")

        page2 = Page.objects.get(pk=2)
        page2.rawcontent_set.create(region="main", ordering=0, text="Something else")
        page2.rawcontent_set.create(region="main", ordering=1, text="Whatever")

        # Set default, non-caching content proxy
        page2.content_proxy_class = ContentProxy

        if hasattr(self, "assertNumQueries"):
            # 4 queries: Two to get the content types of page and page2, one to
            # fetch all ancestor PKs of page2 and one to materialize the
            # RawContent instances belonging to page's sidebar and page2's
            # main.
            self.assertNumQueries(
                4, lambda: [page2.content.main, page2.content.sidebar]
            )
            self.assertNumQueries(0, page2.content.sidebar[0].render)

        self.assertEqual(
            "".join(c.render() for c in page2.content.main), "Something elseWhatever"
        )
        self.assertEqual(page2.content.sidebar[0].render(), "Something")

        page2 = Page.objects.get(pk=2)
        self.assertEqual(page2._ct_inventory, {})

        # Prime Django content type cache
        for ct in Page._feincms_content_types:
            ContentType.objects.get_for_model(ct)

        if hasattr(self, "assertNumQueries"):
            # 5 queries: Two to get the content types of page and page2, one to
            # fetch all ancestor PKs of page2 and one to materialize the
            # RawContent instances belonging to page's sidebar and page2's main
            # and a few queries to update the pages _ct_inventory attributes:
            # - one update to update page2
            # - one update to clobber the _ct_inventory attribute of all
            #   descendants of page2
            self.assertNumQueries(
                5, lambda: [page2.content.main, page2.content.sidebar]
            )
            self.assertNumQueries(0, page2.content.sidebar[0].render)

        self.assertEqual(page2.content.sidebar[0].render(), "Something")

        # Reload, again, to test ct_tracker extension
        page2 = Page.objects.get(pk=2)

        if hasattr(self, "assertNumQueries"):
            self.assertNumQueries(
                1, lambda: [page2.content.main, page2.content.sidebar]
            )

        self.assertNotEqual(page2._ct_inventory, {})

    def test_17_page_template_tags(self):
        self.create_default_page_set()

        page1 = Page.objects.get(pk=1)
        page2 = Page.objects.get(pk=2)

        page2.language = "de"
        page2.translation_of = page1
        page2.active = True
        page2.in_navigation = True
        page2.save()

        page3 = Page.objects.create(
            parent=page2,
            title="page3",
            slug="page3",
            language="en",
            active=True,
            in_navigation=True,
            publication_date=datetime(2001, 1, 1),
        )

        # reload these two, their mptt attributes have changed
        page1 = Page.objects.get(pk=1)
        page2 = Page.objects.get(pk=2)

        context = template.Context({"feincms_page": page2, "page3": page3})

        t = template.Template(
            "{% load feincms_page_tags %}{% feincms_parentlink of feincms_page"
            " level=1 %}"
        )
        self.assertEqual(t.render(context), "/test-page/")

        t = template.Template(
            "{% load feincms_page_tags %}{% feincms_languagelinks for"
            " feincms_page as links %}{% for key, name, link in links %}"
            "{{ key }}:{{ link }}{% if not forloop.last %},{% endif %}"
            "{% endfor %}"
        )
        self.assertEqual(
            t.render(context), "en:/test-page/,de:/test-page/test-child-page/"
        )

        t = template.Template(
            "{% load feincms_page_tags %}{% feincms_languagelinks for page3"
            " as links %}{% for key, name, link in links %}{{ key }}:"
            "{{ link }}{% if not forloop.last %},{% endif %}{% endfor %}"
        )
        self.assertEqual(
            t.render(context), "en:/test-page/test-child-page/page3/,de:None"
        )

        t = template.Template(
            "{% load feincms_page_tags %}{% feincms_languagelinks for page3"
            " as links existing %}{% for key, name, link in links %}{{ key }}:"
            "{{ link }}{% if not forloop.last %},{% endif %}{% endfor %}"
        )
        self.assertEqual(t.render(context), "en:/test-page/test-child-page/page3/")

        t = template.Template(
            "{% load feincms_page_tags %}{% feincms_languagelinks for"
            " feincms_page as links excludecurrent=1 %}"
            "{% for key, name, link in links %}{{ key }}:{{ link }}"
            "{% if not forloop.last %},{% endif %}{% endfor %}"
        )
        self.assertEqual(t.render(context), "en:/test-page/")

        t = template.Template(
            "{% load feincms_page_tags %}"
            "{% feincms_nav feincms_page level=1 as nav %}"
            "{% for p in nav %}{{ p.get_absolute_url }}"
            "{% if not forloop.last %},{% endif %}{% endfor %}"
        )
        self.assertEqual(t.render(context), "")

        # XXX should the other template tags not respect the in_navigation
        # setting too?
        page1.active = True
        page1.in_navigation = True
        page1.save()

        self.assertEqual(t.render(context), "/test-page/")

        t = template.Template(
            "{% load feincms_page_tags %}"
            "{% feincms_nav feincms_page level=2 as nav %}"
            "{% for p in nav %}{{ p.get_absolute_url }}"
            "{% if not forloop.last %},{% endif %}{% endfor %}"
        )
        self.assertEqual(t.render(context), "/test-page/test-child-page/")

        t = template.Template(
            "{% load feincms_page_tags %}"
            "{% feincms_nav request level=2 as nav %}"
            "{% for p in nav %}{{ p.get_absolute_url }}"
            "{% if not forloop.last %},{% endif %}{% endfor %}"
        )

        from django.http import HttpRequest

        request = HttpRequest()
        request.path = "/test-page/"
        self.assertEqual(
            t.render(template.Context({"request": request})),
            "/test-page/test-child-page/",
        )

        t = template.Template(
            "{% load feincms_page_tags %}"
            "{% feincms_nav feincms_page level=99 as nav %}"
            "{% for p in nav %}{{ p.get_absolute_url }}"
            "{% if not forloop.last %},{% endif %}{% endfor %}"
        )
        self.assertEqual(t.render(context), "")

        t = template.Template(
            "{% load feincms_page_tags %}{% feincms_breadcrumbs feincms_page %}"
        )
        rendered = t.render(context)
        self.assertTrue("Test child page" in rendered)
        self.assertTrue(
            'href="/test-page/">Test page</a>' in rendered,
            msg="The parent page should be a breadcrumb link",
        )
        self.assertTrue(
            'href="/test-page/test-child-page/"' not in rendered,
            msg="The current page should not be a link in the breadcrumbs",
        )

        t = template.Template(
            "{% load feincms_page_tags %}"
            "{% feincms_nav feincms_page level=2 depth=2 as nav %}"
            "{% for p in nav %}{{ p.get_absolute_url }}"
            "{% if not forloop.last %},{% endif %}{% endfor %}"
        )
        self.assertEqual(
            t.render(context),
            "/test-page/test-child-page/,/test-page/test-child-page/page3/",
        )

        t = template.Template(
            "{% load feincms_page_tags %}"
            "{% feincms_nav feincms_page level=1 depth=2 as nav %}"
            "{% for p in nav %}{{ p.get_absolute_url }}"
            "{% if not forloop.last %},{% endif %}{% endfor %}"
        )
        self.assertEqual(t.render(context), "/test-page/,/test-page/test-child-page/")

        t = template.Template(
            "{% load feincms_page_tags %}"
            "{% feincms_nav feincms_page level=1 depth=3 as nav %}"
            "{% for p in nav %}{{ p.get_absolute_url }}"
            "{% if not forloop.last %},{% endif %}{% endfor %}"
        )
        self.assertEqual(
            t.render(context),
            "/test-page/,/test-page/test-child-page/,/test-page/test-child-page/page3/",
        )

        t = template.Template(
            "{% load feincms_page_tags %}"
            "{% feincms_nav feincms_page level=3 depth=2 as nav %}"
            "{% for p in nav %}{{ p.get_absolute_url }}"
            "{% if not forloop.last %},{% endif %}{% endfor %}"
        )
        self.assertEqual(t.render(context), "/test-page/test-child-page/page3/")

        t = template.Template(
            "{% load feincms_page_tags %}"
            "{% if feincms_page|is_parent_of:page3 %}yes{% endif %}|"
            "{% if page3|is_parent_of:feincms_page %}yes{% endif %}"
        )
        self.assertEqual(t.render(context), "yes|")

        t = template.Template(
            "{% load feincms_page_tags %}"
            "{% if feincms_page|is_equal_or_parent_of:page3 %}yes{% endif %}|"
            "{% if page3|is_equal_or_parent_of:feincms_page %}yes{% endif %}"
        )
        self.assertEqual(t.render(context), "yes|")

        t = template.Template(
            "{% load feincms_page_tags %}"
            "{% feincms_translatedpage for feincms_page as t1 language=de %}"
            "{% feincms_translatedpage for feincms_page as t2 %}"
            "{{ t1.id }}|{{ t2.id }}"
        )
        self.assertEqual(t.render(context), "2|1")

    def test_17_feincms_nav(self):
        """
        Test feincms_nav some more
        """

        self.login()

        self.create_page_through_admin("Page 1")  # 1
        self.create_page_through_admin("Page 1.1", 1)
        self.create_page_through_admin("Page 1.2", 1)  # 3
        self.create_page_through_admin("Page 1.2.1", 3)
        self.create_page_through_admin("Page 1.2.2", 3)
        self.create_page_through_admin("Page 1.2.3", 3)
        self.create_page_through_admin("Page 1.3", 1)

        self.create_page_through_admin("Page 2")  # 8
        self.create_page_through_admin("Page 2.1", 8)
        self.create_page_through_admin("Page 2.2", 8)
        self.create_page_through_admin("Page 2.3", 8)

        self.create_page_through_admin("Page 3")  # 12
        self.create_page_through_admin("Page 3.1", 12)
        self.create_page_through_admin("Page 3.2", 12)
        self.create_page_through_admin("Page 3.3", 12)  # 15
        self.create_page_through_admin("Page 3.3.1", 15)  # 16
        self.create_page_through_admin("Page 3.3.1.1", 16)
        self.create_page_through_admin("Page 3.3.2", 15)

        self.create_page_through_admin("Page 4")  # 19
        self.create_page_through_admin("Page 4.1", 19)
        self.create_page_through_admin("Page 4.2", 19)

        """
        Creates the following structure:

            1 (1) -+- 1.1 (2)
                   +- 1.2 (3) -+- 1.2.1 (4)
                   |           +- 1.2.2 (5)
                   |           +- 1.2.3 (6)
                   +- 1.3 (7)

            2 (8) -+- 2.1 (9)
                   +- 2.2 (10)
                   +- 2.3 (11)

            3 (12) -+- 3.1 (13)
                    +- 3.2 (14)
                    +- 3.3 (15) -+- 3.3.1 (16) --- 3.3.1.1 (17)
                                 +- 3.3.2 (18)
            4 (19) -+- 4.1 (20)
                    +- 4.2 (21)
        """

        Page.objects.all().update(active=True, in_navigation=True)
        Page.objects.filter(id__in=(5, 9, 19)).update(in_navigation=False)

        tests = [
            (
                {"feincms_page": Page.objects.get(pk=1)},
                (
                    "{% load feincms_page_tags %}"
                    "{% feincms_nav feincms_page level=1 depth=2 as nav %}"
                    "{% for p in nav %}{{ p.get_absolute_url }}"
                    "{% if not forloop.last %},{% endif %}{% endfor %}"
                ),
                (
                    "/page-1/,/page-1/page-11/,/page-1/page-12/,/page-1/page-13/"
                    ",/page-2/,/page-2/page-22/,/page-2/page-23/,/page-3/,/page-"
                    "3/page-31/,/page-3/page-32/,/page-3/page-33/"
                ),
            ),
            (
                {"feincms_page": Page.objects.get(pk=14)},
                (
                    "{% load feincms_page_tags %}"
                    "{% feincms_nav feincms_page level=2 depth=2 as nav %}"
                    "{% for p in nav %}{{ p.get_absolute_url }}"
                    "{% if not forloop.last %},{% endif %}{% endfor %}"
                ),
                (
                    "/page-3/page-31/,/page-3/page-32/,/page-3/page-33/,/page-3/"
                    "page-33/page-331/,/page-3/page-33/page-332/"
                ),
            ),
            (
                {"feincms_page": Page.objects.get(pk=14)},
                (
                    "{% load feincms_page_tags %}"
                    "{% feincms_nav feincms_page level=2 depth=3 as nav %}"
                    "{% for p in nav %}{{ p.get_absolute_url }}"
                    "{% if not forloop.last %},{% endif %}{% endfor %}"
                ),
                (
                    "/page-3/page-31/,/page-3/page-32/,/page-3/page-33/,/page-3/"
                    "page-33/page-331/,/page-3/page-33/page-331/page-3311/,/page"
                    "-3/page-33/page-332/"
                ),
            ),
            (
                {"feincms_page": Page.objects.get(pk=19)},
                (
                    "{% load feincms_page_tags %}"
                    "{% feincms_nav feincms_page level=1 depth=2 as nav %}"
                    "{% for p in nav %}{{ p.get_absolute_url }}"
                    "{% if not forloop.last %},{% endif %}{% endfor %}"
                ),
                (
                    "/page-1/,/page-1/page-11/,/page-1/page-12/,/page-1/page-13"
                    "/,/page-2/,/page-2/page-22/,/page-2/page-23/,/page-3/,/pag"
                    "e-3/page-31/,/page-3/page-32/,/page-3/page-33/"
                ),
            ),
            (
                {"feincms_page": Page.objects.get(pk=1)},
                (
                    "{% load feincms_page_tags %}"
                    "{% feincms_nav feincms_page level=3 depth=1 as nav %}"
                    "{% for p in nav %}{{ p.get_absolute_url }}"
                    "{% if not forloop.last %},{% endif %}{% endfor %}"
                ),
                "",
            ),
        ]

        for c, t, r in tests:
            self.assertEqual(template.Template(t).render(template.Context(c)), r)

        # Test that navigation entries do not exist several times, even with
        # navigation extensions. Apply the PassthroughExtension to a page
        # which does only have direct children, because it does not collect
        # pages further down the tree.
        page = Page.objects.get(pk=8)
        page.navigation_extension = "testapp.navigation_extensions.PassthroughExtension"
        page.save()

        for c, t, r in tests:
            self.assertEqual(template.Template(t).render(template.Context(c)), r)

        # Now check that disabling a page also disables it in Navigation:
        p = Page.objects.get(pk=15)
        tmpl = """{% load feincms_page_tags %}
{% feincms_nav feincms_page level=1 depth=3 as nav %}
{% for p in nav %}{{ p.pk }}{% if not forloop.last %},{% endif %}{% endfor %}
"""

        data = (
            template.Template(tmpl)
            .render(template.Context({"feincms_page": p}))
            .strip(),
        )
        self.assertEqual(
            data, ("1,2,3,4,6,7,8,10,11,12,13,14,15,16,18",), "Original navigation"
        )

        p.active = False
        p.save()
        data = (
            template.Template(tmpl)
            .render(template.Context({"feincms_page": p}))
            .strip(),
        )
        self.assertEqual(
            data,
            ("1,2,3,4,6,7,8,10,11,12,13,14",),
            "Navigation after disabling intermediate page",
        )

        # Same test with feincms_nav
        tmpl = """{% load feincms_page_tags %}
{% feincms_nav feincms_page level=1 depth=3 as nav %}
{% for p in nav %}{{ p.pk }}{% if not forloop.last %},{% endif %}{% endfor %}
"""

        data = (
            template.Template(tmpl)
            .render(template.Context({"feincms_page": p}))
            .strip(),
        )
        self.assertEqual(
            data,
            ("1,2,3,4,6,7,8,10,11,12,13,14",),
            "Navigation after disabling intermediate page",
        )

        p.active = True
        p.save()

        data = (
            template.Template(tmpl)
            .render(template.Context({"feincms_page": p}))
            .strip(),
        )
        self.assertEqual(
            data, ("1,2,3,4,6,7,8,10,11,12,13,14,15,16,18",), "Original navigation"
        )

        # Disabling a toplevel page also hides its grandchildren
        Page.objects.filter(pk=12).update(active=False)
        data = (
            template.Template(tmpl)
            .render(template.Context({"feincms_page": p}))
            .strip(),
        )
        self.assertEqual(
            data,
            ("1,2,3,4,6,7,8,10,11",),
            "Navigation after disabling toplevel page",
        )

    def test_18_default_render_method(self):
        """
        Test the default render() behavior of selecting render_<region> methods
        to do the (not so) heavy lifting.
        """

        class Something(models.Model):
            class Meta:
                abstract = True

            def render_main(self):
                return "Hello"

        # do not register this model in the internal FeinCMS bookkeeping
        # structures
        tmp = Page._feincms_content_types[:]
        type = Page.create_content_type(Something, regions=("notexists",))
        Page._feincms_content_types = tmp

        s = type(region="main", ordering="1")

        self.assertEqual(s.render(), "Hello")

    def test_19_page_manager(self):
        self.create_default_page_set()

        page = Page.objects.get(pk=2)
        page.active = True
        page.save()

        self.assertRaises(
            Page.DoesNotExist,
            lambda: Page.objects.page_for_path(page.get_absolute_url()),
        )
        self.assertRaises(
            Page.DoesNotExist,
            lambda: Page.objects.best_match_for_path(
                page.get_absolute_url() + "something/hello/"
            ),
        )

        self.assertRaises(
            Http404,
            lambda: Page.objects.best_match_for_path("/blabla/blabla/", raise404=True),
        )
        self.assertRaises(
            Http404, lambda: Page.objects.page_for_path("/asdf/", raise404=True)
        )
        self.assertRaises(
            Page.DoesNotExist,
            lambda: Page.objects.best_match_for_path("/blabla/blabla/"),
        )
        self.assertRaises(
            Page.DoesNotExist, lambda: Page.objects.page_for_path("/asdf/")
        )

        request = Empty()
        request.path = request.path_info = page.get_absolute_url()
        request.method = "GET"
        request.get_full_path = lambda: "/xyz/"
        request.GET = {}
        request.META = {}
        request.user = AnonymousUser()

        # tadaa
        from django.utils import translation

        translation.activate(page.language)

        page.active = False
        page.save()

        self.assertRaises(
            Http404, lambda: Page.objects.for_request(request, raise404=True)
        )

        page.active = True
        page.save()

        self.assertRaises(
            Http404, lambda: Page.objects.for_request(request, raise404=True)
        )

        page.parent.active = True
        page.parent.save()
        self.assertEqual(page, Page.objects.for_request(request))

        self.assertEqual(page, Page.objects.page_for_path(page.get_absolute_url()))
        self.assertEqual(
            page,
            Page.objects.best_match_for_path(
                page.get_absolute_url() + "something/hello/"
            ),
        )

        old = feincms_settings.FEINCMS_ALLOW_EXTRA_PATH
        request.path += "hello/"

        feincms_settings.FEINCMS_ALLOW_EXTRA_PATH = False
        self.assertEqual(self.client.get(request.path).status_code, 404)

        feincms_settings.FEINCMS_ALLOW_EXTRA_PATH = True
        self.assertEqual(self.client.get(request.path).status_code, 200)
        self.assertEqual(page, Page.objects.for_request(request, best_match=True))

        feincms_settings.FEINCMS_ALLOW_EXTRA_PATH = old

        page_id = id(request._feincms_page)
        p = Page.objects.for_request(request)
        self.assertEqual(id(p), page_id)

    def test_20_redirects(self):
        self.create_default_page_set()
        page1 = Page.objects.get(pk=1)
        page2 = Page.objects.get(pk=2)

        page2.active = True
        page2.publication_date = timezone.now() - timedelta(days=1)
        page2.override_url = "/blablabla/"
        page2.redirect_to = page1.get_absolute_url()
        page2.save()

        # regenerate cached URLs in the whole tree
        page1.active = True
        page1.save()

        page2 = Page.objects.get(pk=2)

        # page2 has been modified too, but its URL should not have changed
        try:
            self.assertRedirects(
                self.client.get("/blablabla/"), page1.get_absolute_url()
            )
        except TemplateDoesNotExist as e:
            # catch the error from rendering page1
            if e.args != ("feincms_base.html",):
                raise

    def test_21_copy_content(self):
        self.create_default_page_set()
        page = Page.objects.get(pk=1)
        self.login()
        self.create_page_through_admincontent(page)

        page2 = Page.objects.get(pk=2)
        page2.copy_content_from(page)
        self.assertEqual(len(page2.content.main), 1)

    def test_21_copy_content_is_atomic(self):
        self.create_default_page_set()
        page = Page.objects.get(pk=1)
        RawContentType = Page.content_type_for(RawContent)
        for ordering in range(2):
            RawContentType.objects.create(
                parent=page, region="main", ordering=ordering, text="text"
            )

        # The first content block is copied, the second one fails
        def fail_second(content, **kwargs):
            if fail_second.calls:
                raise RuntimeError("copy failed")
            fail_second.calls += 1
            return copy_model_instance(content, **kwargs)

        fail_second.calls = 0

        page2 = Page.objects.get(pk=2)
        with (
            mock.patch("feincms.models.copy_model_instance", fail_second),
            self.assertRaises(RuntimeError),
        ):
            page2.copy_content_from(page)

        self.assertEqual(fail_second.calls, 1)
        self.assertFalse(RawContentType.objects.filter(parent=page2).exists())

    def test_21_replace_content_is_atomic(self):
        self.create_default_page_set()
        page = Page.objects.get(pk=1)
        self.login()
        self.create_page_through_admincontent(page)

        page2 = Page.objects.get(pk=2)
        Page.content_type_for(RawContent).objects.create(
            parent=page2, region="main", ordering=0, text="old"
        )
        with (
            mock.patch.object(
                page2, "copy_content_from", side_effect=RuntimeError("copy failed")
            ),
            self.assertRaises(RuntimeError),
        ):
            page2.replace_content_with(page)

        page2 = Page.objects.get(pk=2)
        self.assertEqual([c.text for c in page2.content.main], ["old"])

    def test_23_navigation_extension(self):
        self.create_default_page_set()

        page = Page.objects.get(pk=1)

        self.assertEqual(len(page.extended_navigation()), 0)

        page.navigation_extension = "testapp.navigation_extensions.PassthroughExtension"

        page2 = Page.objects.get(pk=2)
        page2.active = True
        page2.in_navigation = True
        page2.save()

        self.assertEqual(list(page.extended_navigation()), [page2])

        page.navigation_extension = (
            "testapp.navigation_extensions.ThisExtensionDoesNotExist"
        )

        self.assertEqual(len(page.extended_navigation()), 1)

        page.navigation_extension = "testapp.navigation_extensions.PretenderExtension"

        self.assertEqual(page.extended_navigation()[0].get_absolute_url(), "/asdsa/")

    def test_24_admin_redirects(self):
        self.create_default_page_set()
        self.login()
        page = Page.objects.get(pk=1)

        response = self.create_page_through_admincontent(page, _continue=1)
        self.assertRedirects(response, reverse("admin:page_page_change", args=(1,)))

        response = self.create_page_through_admincontent(page, _addanother=1)
        self.assertRedirects(response, "/admin/page/page/add/")

        response = self.create_page_through_admincontent(page)
        self.assertRedirects(response, "/admin/page/page/")

    def test_25_applicationcontent(self):
        self.create_default_page_set()

        page1 = Page.objects.get(pk=1)
        page1.active = True
        page1.save()

        page = Page.objects.get(pk=2)
        page.active = True
        page.template_key = "theother"
        page.save()

        # Should not be published because the page has no application contents
        # and should therefore not catch anything below it.
        self.is_published(page1.get_absolute_url() + "anything/", False)

        page.applicationcontent_set.create(
            region="main", ordering=0, urlconf_path="testapp.applicationcontent_urls"
        )

        self.assertContains(self.client.get(page.get_absolute_url()), "module_root")
        self.assertContains(
            self.client.get(page.get_absolute_url() + "args_test/abc/def/"), "abc-def"
        )
        self.assertContains(
            self.client.get(page.get_absolute_url() + "kwargs_test/abc/def/"), "def-abc"
        )

        response = self.client.get(page.get_absolute_url() + "full_reverse_test/")
        self.assertContains(response, "home:/test-page/test-child-page/")
        self.assertContains(
            response, "args:/test-page/test-child-page/args_test/xy/zzy/"
        )
        self.assertContains(response, "base:/test/")
        self.assertContains(response, "homeas:/test-page/test-child-page/")

        self.assertEqual(
            app_reverse("ac_module_root", "testapp.applicationcontent_urls"),
            "/test-page/test-child-page/",
        )

        if hasattr(self, "assertNumQueries"):
            self.assertNumQueries(
                0,
                lambda: app_reverse(
                    "ac_module_root", "testapp.applicationcontent_urls"
                ),
            )

        # This should not raise
        self.assertEqual(
            self.client.get(page.get_absolute_url() + "notexists/").status_code, 404
        )

        self.assertContains(
            self.client.get(page.get_absolute_url() + "fragment/"),
            '<span id="something">some things</span>',
        )

        self.assertRedirects(
            self.client.get(page.get_absolute_url() + "redirect/"),
            "http://testserver" + page.get_absolute_url(),
        )

        self.assertEqual(
            app_reverse("ac_module_root", "testapp.applicationcontent_urls"),
            page.get_absolute_url(),
        )

        response = self.client.get(page.get_absolute_url() + "response/")
        self.assertContains(response, "Anything")
        # Ensure response has been wrapped
        self.assertContains(response, "<h2>Main content</h2>")

        # Test standalone behavior
        self.assertEqual(
            self.client.get(
                page.get_absolute_url() + "response/",
                headers={"x-requested-with": "XMLHttpRequest"},
            ).content,
            self.client.get(page.get_absolute_url() + "response_decorated/").content,
        )

        page1.applicationcontent_set.create(
            region="main", ordering=0, urlconf_path="whatever"
        )

        response = self.client.get(page.get_absolute_url() + "alias_reverse_test/")
        self.assertContains(response, "home:/test-page/")
        self.assertContains(response, "args:/test-page/args_test/xy/zzy/")
        self.assertContains(response, "base:/test/")

        self.assertEqual(
            app_reverse("ac_module_root", "testapp.applicationcontent_urls"),
            "/test-page/test-child-page/",
        )
        self.assertEqual(app_reverse("ac_module_root", "whatever"), "/test-page/")

        page.applicationcontent_set.get(
            urlconf_path="testapp.applicationcontent_urls"
        ).delete()

        self.assertEqual(app_reverse("ac_module_root", "whatever"), "/test-page/")

        # Ensure ApplicationContent's admin_fields support works properly
        self.login()
        response = self.client.get(reverse("admin:page_page_change", args=(page1.id,)))

        self.assertContains(response, "exclusive_subpages")
        self.assertContains(response, "custom_field")

        # Check if admin_fields get populated correctly
        app_ct = page1.applicationcontent_set.all()[0]
        app_ct.parameters = '{"custom_field":"val42", "exclusive_subpages": false}'
        app_ct.save()
        response = self.client.get(reverse("admin:page_page_change", args=(page1.id,)))
        self.assertContains(response, "val42")

    def test_26_page_form_initial(self):
        self.create_default_page_set()
        self.login()

        self.assertEqual(
            self.client.get(
                "/admin/page/page/add/?translation_of=1&lang=de"
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.get("/admin/page/page/add/?parent=1").status_code, 200
        )
        self.assertEqual(
            self.client.get("/admin/page/page/add/?parent=2").status_code, 200
        )

    def test_pages_hidden_by_admin_queryset(self):
        self.create_default_page_set()
        page = Page.objects.get(pk=1)
        page.rawcontent_set.create(region="main", ordering=0, text="Hidden content")
        self.login()

        def parent_choices():
            response = self.client.get("/admin/page/page/")
            (spec,) = [
                spec
                for spec in response.context["cl"].filter_specs
                if isinstance(spec, ParentFieldListFilter)
            ]
            return [pk for pk, title in spec.lookup_choices]

        def prefilled():
            response = self.client.get("/admin/page/page/add/?parent=1")
            return response.context["adminform"].form.initial

        preview_url = f"{page.get_absolute_url()}_preview/{page.pk}/"
        self.assertContains(self.client.get(preview_url), "Hidden content")
        self.assertEqual(parent_choices(), [1])
        self.assertEqual(prefilled()["parent"], "1")

        # Extensions wrap the instance's get_queryset
        modeladmin = admin.site._registry[Page]
        get_queryset = modeladmin.get_queryset
        with mock.patch.object(
            modeladmin,
            "get_queryset",
            lambda request: get_queryset(request).exclude(pk=1),
        ):
            self.assertEqual(self.client.get(preview_url).status_code, 404)
            self.assertEqual(parent_choices(), [])
            self.assertNotIn("parent", prefilled())

            # Hidden pages can't become the parent of new pages
            response = self.create_page_through_admin(
                "Below hidden", slug="below-hidden", parent=1
            )
            self.assertEqual(response.status_code, 200)
            self.assertIn("parent", response.context["adminform"].form.errors)
            self.assertFalse(Page.objects.filter(slug="below-hidden").exists())

            # ... nor the symlinked page or the original of a translation
            for field in ["symlinked_page", "translation_of"]:
                with self.subTest(field=field):
                    slug = field.replace("_", "-")
                    response = self.create_page_through_admin(
                        slug, slug=slug, language="de", **{field: 1}
                    )
                    self.assertEqual(response.status_code, 200)
                    self.assertIn(field, response.context["adminform"].form.errors)
                    self.assertFalse(Page.objects.filter(slug=slug).exists())

            # ... nor the new parent of a page moved next to its children
            other = self.create_page("Other")
            response = self.client.post(
                "/admin/page/page/",
                {
                    "cmd": "move_node",
                    "cut_item": other.pk,
                    "pasted_on": 2,
                    "position": "left",
                },
            )
            self.assertContains(response, "FAIL, no permission.")
            other.refresh_from_db()
            self.assertIsNone(other.parent_id)

        # Visible ones can
        self.create_page_through_admin("Below visible", slug="below-visible", parent=1)
        self.assertEqual(Page.objects.get(slug="below-visible").parent_id, 1)

    def test_add_translation(self):
        self.create_default_page_set()
        original = Page.objects.get(pk=1)
        original.rawcontent_set.create(region="main", ordering=0, text="Hello")
        self.login()

        self.assertEqual(
            self.client.get("/admin/page/page/add/?parent=abc").status_code, 200
        )

        # Malformed and unknown pks are ignored
        for pk in ["abc", "42"]:
            response = self.client.get(
                f"/admin/page/page/add/?translation_of={pk}&language=de"
            )
            self.assertEqual(response.status_code, 200)
            self.assertNotIn("adding_translation", response.context)

        # Pages hidden by the admin's queryset are ignored too
        # Extensions wrap the instance's get_queryset
        modeladmin = admin.site._registry[Page]
        get_queryset = modeladmin.get_queryset
        with mock.patch.object(
            modeladmin,
            "get_queryset",
            lambda request: get_queryset(request).exclude(pk=1),
        ):
            response = self.client.get(
                "/admin/page/page/add/?translation_of=1&language=de"
            )
            self.assertNotIn("adding_translation", response.context)

            self.create_page_through_admin(
                "Hidden",
                slug="hidden",
                language="de",
                query="?translation_of=1&language=de",
                _copy_content_from_original="1",
            )
            self.assertFalse(Page.objects.get(slug="hidden").rawcontent_set.exists())

        response = self.client.get("/admin/page/page/add/?translation_of=1&language=de")
        self.assertTrue(response.context["adding_translation"])
        self.create_page_through_admin(
            "Visible",
            slug="visible",
            language="de",
            query="?translation_of=1&language=de",
            _copy_content_from_original="1",
        )
        self.assertEqual(
            [
                content.text
                for content in Page.objects.get(slug="visible").rawcontent_set.all()
            ],
            ["Hello"],
        )

    def test_add_translation_permissions(self):
        self.create_default_page_set()
        Page.objects.get(pk=1).rawcontent_set.create(
            region="main", ordering=0, text="Hello"
        )

        user = User.objects.create_user("editor", password="editor", is_staff=True)

        def add_translation(slug, *permissions):
            user.user_permissions.set(
                Permission.objects.filter(
                    codename__in=permissions, content_type__app_label="page"
                )
            )
            # A fresh instance, the permissions are cached
            self.client.force_login(User.objects.get(pk=user.pk))
            self.create_page_through_admin(
                slug,
                slug=slug,
                language="de",
                query="?translation_of=1&language=de",
                _copy_content_from_original="1",
            )
            return [
                content.text
                for content in Page.objects.get(slug=slug).rawcontent_set.all()
            ]

        # Users who may not see the original don't get its content
        self.assertEqual(add_translation("add-only", "add_page"), [])
        # Content types the user may not add aren't copied
        self.assertEqual(
            add_translation("no-content", "add_page", "view_page"),
            [],
        )
        self.assertEqual(
            add_translation("copied", "add_page", "view_page", "add_rawcontent"),
            ["Hello"],
        )

    def test_symlink_permissions(self):
        self.create_default_page_set()
        user = User.objects.create_user("editor", password="editor", is_staff=True)

        for slug, permissions, symlinked_page_id in [
            ("add-only", ["add_page", "view_page"], None),
            ("may-change", ["add_page", "change_page"], 1),
        ]:
            user.user_permissions.set(
                Permission.objects.filter(
                    codename__in=permissions, content_type__app_label="page"
                )
            )
            # A fresh instance, the permissions are cached
            self.client.force_login(User.objects.get(pk=user.pk))
            self.create_page_through_admin(slug, slug=slug, symlinked_page=1)
            self.assertEqual(
                Page.objects.get(slug=slug).symlinked_page_id, symlinked_page_id
            )

    def test_27_cached_url_clash(self):
        self.create_default_page_set()

        page1 = Page.objects.get(pk=1)
        page2 = Page.objects.get(pk=2)

        page1.override_url = "/"
        page1.active = True
        page1.save()

        self.login()
        self.assertContains(
            self.create_page_through_admincontent(page2, active=True, override_url="/"),
            "already taken by",
        )

    def test_28_applicationcontent_reverse(self):
        self.create_default_page_set()
        page1 = Page.objects.get(pk=1)
        page1.active = True
        page1.save()

        page = Page.objects.get(pk=2)
        page.active = True
        page.template_key = "theother"
        page.save()
        page.applicationcontent_set.create(
            region="main", ordering=0, urlconf_path="testapp.applicationcontent_urls"
        )

        # test app_reverse
        self.assertEqual(
            app_reverse("ac_module_root", "testapp.applicationcontent_urls"),
            page.get_absolute_url(),
        )

        # when specific applicationcontent exists more then once reverse should
        # return the URL of the first (ordered by primary key) page.
        self.login()
        self.create_page_through_admin(title="Home DE", language="de", active=True)
        page_de = Page.objects.get(title="Home DE")
        self.create_page_through_admin(
            title="Child 1 DE", language="de", parent=page_de.id, active=True
        )
        page_de_1 = Page.objects.get(title="Child 1 DE")
        page_de_1.applicationcontent_set.create(
            region="main", ordering=0, urlconf_path="testapp.applicationcontent_urls"
        )

        page.active = False
        page.save()

        settings.TEMPLATE_DIRS = (os.path.join(os.path.dirname(__file__), "templates"),)
        self.client.get(page_de_1.get_absolute_url())
        self.assertEqual(
            app_reverse("ac_module_root", "testapp.applicationcontent_urls"),
            page_de_1.get_absolute_url(),
        )

        page.active = True
        page.save()

        self.client.get(page1.get_absolute_url())
        self.assertEqual(
            app_reverse("ac_module_root", "testapp.applicationcontent_urls"),
            page.get_absolute_url(),
        )

    def test_29_medialibrary_admin(self):
        self.create_default_page_set()
        self.login()

        page = Page.objects.get(pk=1)

        mediafile = MediaFile.objects.create(file="somefile.jpg")
        page.mediafilecontent_set.create(
            mediafile=mediafile, region="main", type="default", ordering=1
        )

        self.assertContains(
            self.client.get("/admin/medialibrary/mediafile/"), "somefile.jpg"
        )

        import zipfile

        zf = zipfile.ZipFile("test.zip", "w")
        for i in range(10):
            zf.writestr("test%d.txt" % i, "test%d" % i)
        zf.close()

        with open("test.zip", "rb") as handle:
            response = self.client.post(
                "/admin/medialibrary/mediafile/mediafile-bulk-upload/", {"data": handle}
            )
        self.assertRedirects(response, "/admin/medialibrary/mediafile/")

        self.assertEqual(
            MediaFile.objects.count(),
            11,
            "Upload of media files with ZIP does not work",
        )

        dn = os.path.dirname
        path = os.path.join(
            dn(dn(dn(dn(__file__)))), "docs", "images", "tree_editor.png"
        )

        with open(path, "rb") as handle:
            response = self.client.post(
                "/admin/medialibrary/mediafile/add/",
                {
                    "file": handle,
                    "translations-TOTAL_FORMS": 0,
                    "translations-INITIAL_FORMS": 0,
                    "translations-MAX_NUM_FORMS": 10,
                },
            )
        self.assertRedirects(response, "/admin/medialibrary/mediafile/")

        self.assertContains(
            self.client.get("/admin/medialibrary/mediafile/"), "100x100"
        )

        stats = list(MediaFile.objects.values_list("type", flat=True))
        self.assertEqual(len(stats), 12)
        self.assertEqual(stats.count("image"), 2)
        self.assertEqual(stats.count("txt"), 10)

    def test_30_context_processors(self):
        self.create_default_page_set()
        Page.objects.update(active=True, in_navigation=True)

        request = Empty()
        request.GET = {}
        request.META = {}
        request.method = "GET"
        request.path = request.path_info = "/test-page/test-child-page/abcdef/"
        request.get_full_path = lambda: "/test-page/test-child-page/abcdef/"

        ctx = add_page_if_missing(request)
        self.assertEqual(ctx["feincms_page"], request._feincms_page)

    def test_30_custom_page_model(self):
        self.create_default_page_set()
        Page.objects.update(active=True)

        def request():
            request = Empty()
            request.path_info = "/test-page/test-child-page/abcdef/"
            return request

        with mock.patch.object(
            feincms_settings, "FEINCMS_DEFAULT_PAGE_MODEL", "testapp.CustomPage"
        ):
            ctx = add_page_if_missing(request())
            with mock.patch("feincms.shortcuts.render") as render:
                render_to_response_best_match(request(), "fragment.html")

            with mock.patch.object(
                CustomPage.objects,
                "for_request",
                side_effect=CustomPage.DoesNotExist,
            ):
                self.assertEqual(add_page_if_missing(request()), {})

        self.assertIs(type(ctx["feincms_page"]), CustomPage)
        self.assertIs(type(render.call_args.args[2]["feincms_page"]), CustomPage)

    def test_31_sites_framework_associating_with_single_site(self):
        self.login()
        site_2 = Site.objects.create(name="site 2", domain="2.example.com")
        self.create_page_through_admin("site 1 homepage", override_url="/", active=True)
        self.create_page_through_admin(
            "site 2 homepage", override_url="/", site=site_2.id, active=True
        )
        self.assertEqual(Page.objects.count(), 2)
        self.assertEqual(Page.objects.active().count(), 1)

    def test_32_applicationcontent_inheritance20(self):
        self.create_default_page_set()

        page1 = Page.objects.get(pk=1)
        page1.active = True
        page1.save()

        page = Page.objects.get(pk=2)
        page.active = True
        page.template_key = "theother"
        page.save()

        # Should not be published because the page has no application contents
        # and should therefore not catch anything below it.
        self.is_published(page1.get_absolute_url() + "anything/", False)

        page.applicationcontent_set.create(
            region="main", ordering=0, urlconf_path="testapp.applicationcontent_urls"
        )
        page.rawcontent_set.create(
            region="main", ordering=1, text="some_main_region_text"
        )
        page.rawcontent_set.create(
            region="sidebar", ordering=0, text="some_sidebar_region_text"
        )

        self.assertContains(self.client.get(page.get_absolute_url()), "module_root")

        response = self.client.get(page.get_absolute_url() + "inheritance20/")
        self.assertContains(response, "a content 42")
        self.assertContains(response, "b content")
        self.assertNotContains(response, "some_main_region_text")
        self.assertContains(response, "some_sidebar_region_text")
        self.assertNotContains(response, "some content outside")

        response = self.client.get(page.get_absolute_url() + "inheritance20_unpack/")
        self.assertContains(response, "a content 43")
        self.assertIn("yabba dabba", response["cache-control"])

    def test_33_preview(self):
        self.create_default_page_set()
        page = Page.objects.get(pk=1)
        page.template_key = "theother"
        page.save()
        page.rawcontent_set.create(region="main", ordering=0, text="Example content")

        self.login()
        self.assertEqual(self.client.get(page.get_absolute_url()).status_code, 404)
        preview_url = f"{page.get_absolute_url()}_preview/{page.pk}/"
        self.assertContains(self.client.get(preview_url), "Example content")

        # Staff without a permission to see pages in the admin don't get
        # previews
        staff = User.objects.create_user("staff", password="staff", is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(preview_url).status_code, 404)

        for codename in ["view_page", "change_page"]:
            staff.user_permissions.set(
                [
                    Permission.objects.get(
                        codename=codename, content_type__app_label="page"
                    )
                ]
            )
            staff = User.objects.get(pk=staff.pk)  # Drop the permission cache
            self.client.force_login(staff)
            self.assertContains(self.client.get(preview_url), "Example content")

    def test_34_access(self):
        self.create_default_page_set()

        page = Page.objects.get(pk=1)
        page.override_url = "/something/"
        page.save()

        Page.objects.update(active=True)

        self.login()
        self.create_page_through_admin(
            title="redirect page",
            override_url="/",
            redirect_to=page.get_absolute_url(),
            active=True,
        )

        # / -> redirect to /something/
        r = self.client.get("/")
        self.assertRedirects(r, page.get_absolute_url())
        # /something/ should work
        r = self.client.get(page.override_url)
        self.assertEqual(r.status_code, 200)
        # /foo not existant -> 404
        r = self.client.get("/foo/")
        self.assertEqual(r.status_code, 404)

    def test_35_access_with_extra_path(self):
        self.login()
        self.create_page(
            title="redirect again",
            override_url="/",
            redirect_to="/somewhere/",
            active=True,
        )
        self.create_page(title="somewhere", active=True)

        r = self.client.get("/")
        self.assertRedirects(r, "/somewhere/")
        r = self.client.get("/dingdong/")
        self.assertEqual(r.status_code, 404)

        old = feincms_settings.FEINCMS_ALLOW_EXTRA_PATH
        feincms_settings.FEINCMS_ALLOW_EXTRA_PATH = True

        r = self.client.get("/")
        self.assertRedirects(r, "/somewhere/")
        r = self.client.get("/dingdong/")
        self.assertEqual(r.status_code, 404)

        feincms_settings.FEINCMS_ALLOW_EXTRA_PATH = old

    def test_redirect_to_unknown_model(self):
        self.create_page(
            title="redirect", redirect_to="nosuchapp.nosuchmodel:1", active=True
        )
        # The raw value is used as the target, and Django refuses to redirect
        # to its "nosuchapp.nosuchmodel" scheme
        self.assertEqual(self.client.get("/redirect/").status_code, 400)

    def test_redirect_to_widget_label(self):
        self.create_default_page_set()
        user = User.objects.get(username="test")
        self.login()

        def change_form(redirect_to):
            Page.objects.filter(pk=2).update(redirect_to=redirect_to)
            response = self.client.get("/admin/page/page/2/change/")
            self.assertEqual(response.status_code, 200)
            return response

        self.assertContains(
            change_form("page.page:1"), '<strong><a href="/test-page/">Test page</a>'
        )
        self.assertContains(
            change_form(f"auth.user:{user.pk}"), "<strong>test</strong>"
        )
        for redirect_to in ["nosuchapp.nosuchmodel:1", "page.page:42", "/test-page/"]:
            self.assertNotContains(change_form(redirect_to), '<a href="/test-page/">')

    def test_35_redirect_to_inactive_translation(self):
        welcome = self.create_page(title="welcome", active=True, language="en")
        self.create_page(
            title="willkommen", active=False, language="de", translation_of=welcome
        )
        self.create_page(
            title="landing",
            override_url="/",
            redirect_to=welcome.get_absolute_url(),
            active=True,
        )

        r = self.client.get("/", headers={"accept-language": "de"})
        self.assertRedirects(r, "/welcome/", fetch_redirect_response=False)

        Page.objects.filter(language="de").update(active=True)
        r = self.client.get("/", headers={"accept-language": "de"})
        self.assertRedirects(r, "/willkommen/", fetch_redirect_response=False)

    def test_36_sitemaps(self):
        response = self.client.get("/sitemap.xml")
        self.assertContains(response, "<urlset", status_code=200)

        self.login()
        response = self.create_page()
        response = self.client.get("/sitemap.xml")
        self.assertNotContains(response, "<url>", status_code=200)

        page = Page.objects.get()
        page.active = True
        page.in_navigation = True
        page.save()
        response = self.client.get("/sitemap.xml")
        self.assertContains(response, "<url>", status_code=200)

    def test_sitemap_below_inactive_pages(self):
        from feincms.module.page.sitemap import PageSitemap

        root = self.create_page("Root", active=True)
        inactive = self.create_page("Inactive", parent=root, active=False)
        self.create_page("Below inactive", parent=inactive, active=True)
        child = self.create_page("Child", parent=root, active=True)
        self.create_page("Grandchild", parent=child, active=True)
        self.create_page("Other root", active=False)

        pages = PageSitemap(queryset=Page.objects.all()).items()
        self.assertEqual(
            [page.title for page in pages], ["Root", "Child", "Grandchild"]
        )
        self.assertEqual(
            [page.title for page in pages],
            [page.title for page in Page.objects.all() if page.is_active()],
        )
        with self.assertNumQueries(2):
            PageSitemap(queryset=Page.objects.all()).items()

    def test_37_invalid_parent(self):
        self.create_default_page_set()

        page1, page2 = list(Page.objects.order_by("id"))

        page1.parent = page1
        self.assertRaises(InvalidMove, page1.save)

        self.create_page("Page 3", parent=page2)
        page1, page2, page3 = list(Page.objects.order_by("id"))

        page1.parent = page3
        self.assertRaises(InvalidMove, page1.save)

    def test_38_invalid_template(self):
        page = Page()
        page.template_key = "test"
        self.assertEqual(page.template.key, "base")

    def test_39_navigationgroups(self):
        self.create_default_page_set()

        page1, page2 = list(Page.objects.order_by("id"))

        page1.active = True
        page1.in_navigation = True
        page1.save()

        page2.active = True
        page2.in_navigation = True
        page2.navigation_group = "footer"
        page2.save()

        t = template.Template(
            """
{% load feincms_page_tags %}
{% feincms_nav feincms_page level=1 depth=10 group='default' as nav %}
{% for p in nav %}{{ p.get_absolute_url }},{% endfor %}
            """
        )
        str = t.render(template.Context({"feincms_page": page1}))

        self.assertEqual(str.strip(), "/test-page/,")

        t = template.Template(
            """
{% load feincms_page_tags %}
{% feincms_nav feincms_page level=1 depth=10 group='footer' as nav %}
{% for p in nav %}{{ p.get_absolute_url }},{% endfor %}
            """
        )
        str = t.render(template.Context({"feincms_page": page1}))

        self.assertEqual(str.strip(), "/test-page/test-child-page/,")

    def test_40_page_is_active(self):
        self.create_default_page_set()

        page1, page2 = list(Page.objects.order_by("id"))

        self.assertTrue(
            feincms_page_tags.page_is_active({"feincms_page": page1}, page1)
        )
        self.assertTrue(
            feincms_page_tags.page_is_active({"feincms_page": page2}, page1)
        )
        self.assertFalse(
            feincms_page_tags.page_is_active({"feincms_page": page1}, page2)
        )

        p = PagePretender(title="bla", slug="bla", url="/test-page/whatsup/")

        self.assertTrue(
            feincms_page_tags.page_is_active({}, p, path="/test-page/whatsup/test/")
        )
        self.assertFalse(feincms_page_tags.page_is_active({}, p, path="/test-page/"))

        self.assertTrue(
            feincms_page_tags.page_is_active(
                {"feincms_page": page1}, p, path="/test-page/whatsup/test/"
            )
        )
        self.assertFalse(
            feincms_page_tags.page_is_active(
                {"feincms_page": page2}, p, path="/test-page/"
            )
        )

        # A pretender URL without a trailing slash must not match a
        # sibling path that merely shares it as a prefix.
        p2 = PagePretender(title="bla", slug="bla", url="/test-page/whatsup")
        self.assertTrue(
            feincms_page_tags.page_is_active({}, p2, path="/test-page/whatsup")
        )
        self.assertTrue(
            feincms_page_tags.page_is_active({}, p2, path="/test-page/whatsup/test/")
        )
        self.assertFalse(
            feincms_page_tags.page_is_active({}, p2, path="/test-page/whatsup2/")
        )

    def test_41_templatecontent(self):
        page = self.create_page(active=True)
        page.templatecontent_set.create(
            region="main", ordering=10, template="templatecontent_1.html"
        )

        # The empty form contains the template option.
        self.login()
        self.assertContains(
            self.client.get(reverse("admin:page_page_change", args=(page.id,))),
            '<option value="templatecontent_1.html">template 1</option>',
        )

        response = self.client.get(page.get_absolute_url())
        self.assertContains(response, "TemplateContent_1")
        self.assertContains(response, "#42#")

    def change_page_through_admin(self, page, **kwargs):
        # Without inline forms: their parent ids would have to match the page
        no_inlines = {
            f"{prefix}-TOTAL_FORMS": 0
            for prefix in (
                "rawcontent_set",
                "mediafilecontent_set",
                "templatecontent_set",
                "applicationcontent_set",
            )
        }
        return self.create_page_through_admincontent(page, **no_inlines, **kwargs)

    def test_42_move_page_updates_cached_url(self):
        p1 = self.create_page("p1")
        p2 = self.create_page("p2")
        child = self.create_page("c", parent=p1)
        grandchild = self.create_page("g", parent=child)

        # django-mptt refreshes the tree fields before moving the node, which
        # restored the old _cached_url
        child = Page.objects.get(pk=child.pk)
        child.parent = p2
        child.save()

        child.refresh_from_db()
        grandchild.refresh_from_db()
        self.assertEqual(child._cached_url, "/p2/c/")
        self.assertEqual(grandchild._cached_url, "/p2/c/g/")

        # Moving it through the admin works the same way
        self.login()
        self.assertEqual(
            self.change_page_through_admin(child, parent=p1.pk).status_code,
            302,
        )
        child.refresh_from_db()
        grandchild.refresh_from_db()
        self.assertEqual(child._cached_url, "/p1/c/")
        self.assertEqual(grandchild._cached_url, "/p1/c/g/")

    def test_43_cached_url_with_update_fields(self):
        p1 = self.create_page("p1")
        child = self.create_page("c", parent=p1)
        grandchild = self.create_page("g", parent=child)

        child.slug = "cc"
        child.save(update_fields=["slug"])

        child.refresh_from_db()
        grandchild.refresh_from_db()
        self.assertEqual(child._cached_url, "/p1/cc/")
        self.assertEqual(grandchild._cached_url, "/p1/cc/g/")

    def test_44_cached_url_clash_with_new_parent(self):
        a = self.create_page("a", active=True)
        b = self.create_page("b", active=True)
        moved = self.create_page("s", parent=a, active=True)
        self.create_page("s", parent=b, active=True)

        # The URL check uses the parent the page is moved to
        self.login()
        self.assertContains(
            self.change_page_through_admin(moved, parent=b.pk, active=True),
            "already taken by",
        )
        moved.refresh_from_db()
        self.assertEqual(moved.parent, a)
        self.assertEqual(moved._cached_url, "/a/s/")

    def test_45_unknown_mediafile_in_raw_id_field(self):
        self.create_default_page_set()
        page = Page.objects.get(pk=1)

        # The form is shown again with the error instead of crashing in the
        # media file widget
        self.login()
        for value in ("999", "abc"):
            with self.subTest(value=value):
                self.assertContains(
                    self.create_page_through_admincontent(
                        page, **{"mediafilecontent_set-0-mediafile": value}
                    ),
                    "Select a valid choice",
                )

    def test_46_app_reverse_escapes(self):
        page = self.create_page(active=True)
        page.applicationcontent_set.create(
            region="main", ordering=0, urlconf_path="testapp.applicationcontent_urls"
        )
        prefix = page.get_absolute_url()

        def render(source, term):
            return template.Template(
                "{% load applicationcontent_tags %}" + source
            ).render(template.Context({"term": term}))

        tag = '{% app_reverse "ac_args_test" "testapp.applicationcontent_urls" term "b" %}'
        # reverse() percent-encodes "<> but leaves ' alone
        self.assertEqual(render(tag, "x'y"), f"{prefix}args_test/x&#x27;y/b/")
        self.assertEqual(render(tag, "plain"), f"{prefix}args_test/plain/b/")
        self.assertEqual(
            render("{% autoescape off %}" + tag + "{% endautoescape %}", "x'y"),
            f"{prefix}args_test/x'y/b/",
        )
        # The variable is escaped where it is output
        self.assertEqual(
            render(
                '{% app_reverse "ac_args_test" "testapp.applicationcontent_urls"'
                ' term "b" as url %}{{ url }}',
                "x'y",
            ),
            f"{prefix}args_test/x&#x27;y/b/",
        )

    def test_47_render_region_appcontent_html(self):
        page = self.create_page(active=True)
        page.applicationcontent_set.create(
            region="main", ordering=0, urlconf_path="testapp.applicationcontent_urls"
        )
        # What ApplicationContent.process() stores for the application's HTML
        (content,) = page.content.all_of_type(ApplicationContent)
        content.rendered_result = mark_safe("<b>x</b>")

        self.assertEqual(
            template.Template(
                "{% load applicationcontent_tags %}"
                '{% feincms_render_region_appcontent page "main" request %}'
            ).render(
                template.Context({"page": page, "request": RequestFactory().get("/")})
            ),
            "<b>x</b>",
        )

    def test_48_app_reverse_without_page_in_active_language(self):
        pages = [
            self.create_page(title, active=True, language="de")
            for title in ("Erste", "Zweite")
        ]
        for page in pages:
            page.applicationcontent_set.create(
                region="main",
                ordering=0,
                urlconf_path="testapp.applicationcontent_urls",
            )
        cache.clear()
        self.addCleanup(cache.clear)

        # No application page in the active language: the first one is used
        with translation.override("en"):
            self.assertEqual(
                app_reverse("ac_module_root", "testapp.applicationcontent_urls"),
                pages[0].get_absolute_url(),
            )
