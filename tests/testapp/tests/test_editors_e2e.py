"""
End-to-end tests for the item editor and the tree editor, which run on the
bundled jQuery and jQuery UI.

Run with: tox -e e2e
"""

import os


try:
    import pytest
    from playwright.sync_api import expect

    PLAYWRIGHT_AVAILABLE = True
except ImportError:
    PLAYWRIGHT_AVAILABLE = False
    pytest = None
    expect = None

from django.contrib.auth.models import User

from feincms.module.page.models import Page


os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")


if PLAYWRIGHT_AVAILABLE:

    @pytest.fixture
    def admin_page(page, live_server):
        User.objects.create_superuser("admin", "admin@test.com", "testpass123")
        # Keep the whole changelist table inside the viewport
        page.set_viewport_size({"width": 1920, "height": 1080})
        page.goto(f"{live_server.url}/admin/login/")
        page.fill("#id_username", "admin")
        page.fill("#id_password", "testpass123")
        page.click('input[type="submit"]')

        errors = []
        page.on("pageerror", errors.append)
        yield page
        assert errors == []

    def drag(page, source, target_x, target_y):
        box = source.bounding_box()
        viewport = page.viewport_size
        # The mouse cannot reach elements outside the viewport
        assert box["x"] + box["width"] <= viewport["width"], (box, viewport)
        assert box["y"] + box["height"] <= viewport["height"], (box, viewport)
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.down()
        page.mouse.move(target_x, target_y, steps=10)
        page.mouse.up()

    @pytest.mark.django_db
    @pytest.mark.e2e
    def test_item_editor(admin_page, live_server):
        page = admin_page
        test_page = Page.objects.create(
            title="Test Page", slug="test-page", template_key="base"
        )
        test_page.rawcontent_set.create(region="main", ordering=0, text="first")
        test_page.rawcontent_set.create(region="main", ordering=1, text="second")

        page.goto(f"{live_server.url}/admin/page/page/{test_page.pk}/change/")
        page.wait_for_load_state("load")
        items = page.locator("#main_body .order-machine fieldset.order-item")
        expect(items).to_have_count(2)

        # Add a content block through the select of the main region
        page.locator("#main_body select[name=order-machine-add-select]").select_option(
            "rawcontent"
        )
        expect(items).to_have_count(3)
        items.nth(2).locator("textarea").fill("third")

        # Drag "second" above "first" (jQuery UI sortable)
        first = items.nth(0).bounding_box()
        drag(page, items.nth(1).locator(".handle"), first["x"] + 20, first["y"] + 2)
        expect(items.nth(0).locator("textarea")).to_have_value("second")

        page.click("input[name=_continue]")
        expect(page.locator(".messagelist .success")).to_be_visible()
        assert [
            content.text for content in test_page.rawcontent_set.order_by("ordering")
        ] == ["second", "first", "third"]

    @pytest.mark.django_db
    @pytest.mark.e2e
    def test_tree_editor(admin_page, live_server):
        page = admin_page
        first = Page.objects.create(
            title="First", slug="first", template_key="base", in_navigation=False
        )
        second = Page.objects.create(title="Second", slug="second", template_key="base")

        page.goto(f"{live_server.url}/admin/page/page/")

        # Toggle a boolean through the AJAX checkbox
        page.locator(f"#wrap_in_navigation_{first.pk} input").click()
        expect(page.locator(f"#wrap_in_navigation_{first.pk} input")).to_be_checked()
        page.wait_for_load_state("networkidle")
        first.refresh_from_db()
        assert first.in_navigation

        # Failed requests are reported and the checkbox is reset
        page.route("**/admin/page/page/", lambda route: route.abort())
        checkbox = page.locator(f"#wrap_in_navigation_{second.pk} input")
        expect(checkbox).not_to_be_checked()
        with page.expect_event("dialog") as dialog_info:
            checkbox.click()
        assert "Unable to toggle in_navigation" in dialog_info.value.message
        dialog_info.value.dismiss()
        expect(checkbox).not_to_be_checked()
        page.unroute("**/admin/page/page/")

        def row(page_):
            return page.locator(f'.tree-node[data-pk="{page_.pk}"]').locator(
                "xpath=ancestor::tr"
            )

        # Drag the second page onto the middle of the first one's row
        box = row(first).bounding_box()
        with page.expect_navigation():
            drag(
                page,
                row(second).locator("div.drag-handle"),
                box["x"] + 200,
                box["y"] + box["height"] / 2,
            )
        second.refresh_from_db()
        assert second.parent == first

        # The first page has children now, which can be collapsed
        expect(row(second)).to_be_visible()
        row(first).locator(".tree-node").click()
        expect(row(second)).to_be_hidden()
