"""Exercise the actual WebView menu with isolated, synthetic accounts."""
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright
from test_mobile_attachment_layout import route


def test_dialogs():
    requests = []
    errors = []

    def handle(req):
        path = urlsplit(req.request.url).path
        if path in ("/api/threads/pin", "/api/threads/rename"):
            data = req.request.post_data_json
            requests.append(data)
            return req.fulfill(json=dict(panelPins=["t"] if data.get("pinned") else []))
        return route(req)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport=dict(width=384, height=820), is_mobile=True,
                                has_touch=True, user_agent="Mozilla/5.0 CodexDeskAndroid/2.1.2 AppUpdate/1")
        page.set_default_timeout(5000)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.route("**/*", handle)
        page.goto("https://test.invalid/")
        page.tap("#open")
        more = 'nav button[aria-label="对话设置"]'
        page.tap(more)
        page.wait_for_selector("#options[open]")
        assert page.inner_text("#pin") == "置顶"
        assert not page.is_visible("#rename input")
        assert not page.evaluate("document.activeElement.matches('input,textarea')")
        assert not requests
        page.touchscreen.tap(12, 12)
        page.wait_for_selector("#options", state="hidden")
        for pin in [True, False]:
            page.tap(more)
            assert page.inner_text("#pin") == ("置顶" if pin else "取消置顶")
            page.tap("#pin")
            page.wait_for_function("on => !!document.querySelector('nav h3') && (document.querySelector('nav h3').textContent === '置顶') === on", arg=pin)
            assert requests[-1]["pinned"] is pin and "title" not in requests[-1]
        page.tap(more)
        page.tap("#editName")
        assert page.is_visible("#rename input:focus")
        assert page.input_value("#rename input") == "附件排版"
        page.fill("#rename input", "新名称")
        page.tap("#rename button")
        page.wait_for_selector("nav button[title=新名称]")
        assert requests[-1]["title"] == "新名称"
        assert all(x["threadId"] == "t" for x in requests)
        page.tap("nav button[title=新名称]")
        page.tap("#title")
        assert page.is_visible("#options") and not page.is_visible("#nameDialog")
        page.evaluate("goBack()")
        assert not page.is_visible("dialog[open]")
        assert len(requests) == 3 and not errors, errors
        browser.close()
