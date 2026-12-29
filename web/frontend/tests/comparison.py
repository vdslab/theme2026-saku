"""Local integration checks against make web-dev. See tests/README.md."""

import os

from playwright.sync_api import (  # pyright: ignore[reportMissingImports]
    Page,
    Route,
    expect,
    sync_playwright,
)

URL = "http://localhost:5173/"


def check_layout(page: Page) -> None:
    page.goto(URL)
    expect(page.locator(".layout-svg")).to_have_count(4)
    expect(page.locator(".preset-picker option")).to_have_count(6)
    for language in ["en", "ja"]:
        if language == "ja":
            page.locator(".lang-btn").click()
        expect(page.locator("html")).to_have_attribute("lang", language)
        for width, height in [(1440, 900), (1024, 768), (390, 844), (320, 650)]:
            page.set_viewport_size({"width": width, "height": height})
            assert page.evaluate("document.body.scrollWidth") <= width
            rects = page.locator(".layout-svg").evaluate_all(
                "els => els.map(e => e.getBoundingClientRect().y)"
            )
            assert rects[0] < height
            if width >= 1024:
                assert rects[0] == rects[1] < rects[2] == rects[3], rects
            print(language, width, "first diagram:", round(rects[0]))

        # Check each form at the narrowest width, including the seed controls.
        for tab in page.locator(".tab-btn").all():
            tab.click()
            assert page.evaluate("document.body.scrollWidth") <= 320
        page.locator(".tab-btn").first.click()

    page.set_viewport_size({"width": 390, "height": 844})
    if os.getenv("SAVE_SCREENSHOTS") == "1":
        page.screenshot(path="output/web_comparison_ux_20261217/after-390.png")
        page.set_viewport_size({"width": 1440, "height": 900})
        page.screenshot(path="output/web_comparison_ux_20261217/after-1440.png")
        page.set_viewport_size({"width": 390, "height": 844})
    expect(page.locator("tbody tr").first.locator("td")).to_have_text(
        ["0", "0", "2", "1"]
    )
    expect(page.locator(".torus svg.layout-svg rect")).to_have_count(9)
    expect(page.locator(".cylinder svg.layout-svg rect")).to_have_count(3)
    page.get_by_label("周囲タイル").uncheck()
    expect(page.locator(".torus svg.layout-svg rect")).to_have_count(1)
    expect(page.locator(".cylinder svg.layout-svg rect")).to_have_count(1)
    page.get_by_label("凡例").uncheck()
    expect(page.locator(".legend-bar")).to_have_count(0)
    for mode in ["トーラス", "円筒", "dot", "放射型"]:
        page.get_by_role("button", name=mode, exact=True).click()
        expect(page.locator(".layout-svg")).to_have_count(1)
        page.get_by_role("button", name="拡大").click()
        reset = page.get_by_role("button", name="表示リセット")
        expect(reset).to_contain_text("125%")
        reset.click()
        expect(reset).to_contain_text("100%")
    canvas = page.locator(".layout-svg")
    canvas.hover()
    page.keyboard.down("Shift")
    page.mouse.wheel(0, -120)
    page.keyboard.up("Shift")
    expect(reset).to_contain_text("112%")
    reset.click()
    page.get_by_role("button", name="4手法比較").click()
    page.locator(".preset-picker select").select_option("dag_12")
    expect(page.locator(".summary-stats")).to_contain_text("12 頂点")
    expect(page.locator(".layout-svg")).to_have_count(4, timeout=15000)
    page.get_by_role("button", name="テキスト入力").click()
    page.locator("textarea").fill("0 -> 0")
    page.get_by_role("button", name="入力グラフを適用").click()
    expect(page.get_by_role("alert")).to_contain_text("Self-loop")
    expect(page.locator(".summary-stats")).to_contain_text("12 頂点")


def check_requests(page: Page) -> None:
    # Reproduce delayed responses without relying on wall-clock sleeps.
    delayed: list[Route] = []
    page.route("**/api/graph/presets", delayed.append)
    page.goto(URL)
    expect(page.locator(".layout-svg")).to_have_count(4)
    page.route("**/api/layout/torus", delayed.append)
    page.get_by_role("button", name="Custom").click()
    page.locator("textarea").fill("0 -> 1\n1 -> 2\n2 -> 0")
    with page.expect_request("**/api/layout/torus"):
        page.get_by_role("button", name="Apply Custom Graph").click()
    expect(page.locator(".torus .canvas-status")).to_be_visible()
    expect(page.locator("tbody tr").first.locator("td").first).to_have_text("—")
    assert delayed[-1].request.url.endswith("torus")
    page.unroute("**/api/layout/torus")
    for route in delayed:
        if route.request.url.endswith("presets"):
            route.continue_()
        else:
            route.fulfill(status=503)
    expect(page.locator(".torus [role=alert]")).to_contain_text("HTTP 503")
    page.get_by_role("button", name="Retry").click()
    expect(page.locator(".layout-svg")).to_have_count(4)
    page.get_by_role("button", name="Presets").click()
    expect(page.locator(".preset-picker option")).to_have_count(7)
    expect(page.locator(".summary-stats")).to_contain_text("3 nodes")
    page.get_by_role("button", name="Generator").click()
    page.route("**/api/graph/generate", lambda route: route.fulfill(status=422))
    page.get_by_role("button", name="Generate & Layout").click()
    expect(page.locator(".input-panel [role=alert]")).to_be_visible()
    expect(page.locator(".layout-svg")).to_have_count(4)
    page.unroute("**/api/graph/generate")
    page.get_by_role("button", name="Generate & Layout").click()
    expect(page.locator(".summary-stats")).to_contain_text("14 nodes")
    expect(page.locator(".layout-svg")).to_have_count(4, timeout=20000)


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
        for check in [check_layout, check_requests]:
            session = browser.new_page()
            errors = []
            session.on("pageerror", errors.append)
            check(session)
            assert not errors, errors
            session.close()
        browser.close()
