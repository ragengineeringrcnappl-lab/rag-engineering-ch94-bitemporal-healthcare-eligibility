"""Captures screenshots of the running UI into docs/screenshots/ for the README.

Usage (stack running on http://localhost:8203):
  pip install playwright && python -m playwright install chromium
  python scripts/take_screenshots.py
"""

from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://localhost:8203"
OUT = Path(__file__).resolve().parents[1] / "docs" / "screenshots"


def sign_in(page, principal: str) -> None:
    page.select_option("select[aria-label='demo identity']", principal)
    page.wait_for_timeout(900)


def nav(page, label: str) -> None:
    page.get_by_role("button", name=label, exact=False).first.click()
    page.wait_for_timeout(800)


def preset(page, label_part: str) -> None:
    page.get_by_role("button", name=label_part, exact=False).first.click()
    page.wait_for_timeout(300)


def ask(page) -> None:
    page.get_by_role("button", name="Ask", exact=True).click()
    page.wait_for_timeout(2600)


def shot(page, name: str) -> None:
    page.wait_for_timeout(900)
    page.screenshot(path=str(OUT / name), full_page=True)
    print("saved", name)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(BASE)
        page.wait_for_timeout(1200)
        sign_in(page, "ca-khan")

        preset(page, "Historical valid time")
        ask(page)
        shot(page, "01-ask-valid-time-in-network.png")

        preset(page, "Retroactive correction")
        ask(page)
        shot(page, "02-ask-retroactive-correction.png")

        preset(page, "Expired provider")
        ask(page)
        shot(page, "03-ask-temporal-join-rejections.png")

        preset(page, "Overlapping contradictory")
        ask(page)
        shot(page, "04-ask-conflict-routed.png")

        preset(page, "Ambiguous member alias")
        ask(page)
        shot(page, "05-ask-ambiguous-identity.png")

        sign_in(page, "ms-rivera")
        preset(page, "Member outside the caller")
        ask(page)
        shot(page, "06-ask-scope-denied.png")

        sign_in(page, "ca-khan")
        preset(page, "Known as of 2025-02-01")
        ask(page)
        shot(page, "07-ask-known-as-of.png")

        nav(page, "Fact ledger")
        page.get_by_role("button", name="Query as of").click()
        page.wait_for_timeout(1200)
        page.get_by_text("F-0001", exact=True).first.click()
        page.wait_for_timeout(1200)
        shot(page, "08-fact-ledger-history.png")

        sign_in(page, "ds-nguyen")
        nav(page, "Stewardship")
        shot(page, "09-stewardship-conflicts.png")

        nav(page, "Audit trail")
        sign_in(page, "ca-khan")
        nav(page, "Audit trail")
        shot(page, "10-audit-trail.png")

        nav(page, "API reference")
        shot(page, "11-api-reference.png")

        nav(page, "About this Project")
        shot(page, "12-kb-about.png")

        nav(page, "Term Glossary")
        shot(page, "13-kb-glossary.png")

        nav(page, "Tools & Frameworks")
        shot(page, "14-kb-tools.png")

        nav(page, "Explain the Code")
        shot(page, "15-kb-code.png")

        nav(page, "Check My Understanding")
        shot(page, "16-check-understanding.png")
        browser.close()


if __name__ == "__main__":
    main()
