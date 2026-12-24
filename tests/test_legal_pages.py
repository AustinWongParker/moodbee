"""Privacy policy and terms pages, the links to them, and the optional gift (donation) link."""
import pytest

from app import config
from app.config import ConfigError
from conftest import make_app, sign_in

PAGES_DIR = config.WEB_DIR / "pages"


def page_text(name):
    return (PAGES_DIR / f"{name}.html").read_text(encoding="utf-8")


@pytest.mark.parametrize("path", ["/privacy", "/terms"])
def test_legal_pages_are_public(client, path):
    r = client.get(path)
    assert r.status_code == 200
    assert 'data-auth="public"' in r.get_data(as_text=True)


def test_privacy_covers_what_moodbee_does():
    html = page_text("privacy")
    for section in ('id="collect"', 'id="others"', 'id="cookies"', 'id="keep"', 'id="control"',
                    'id="health-data"', 'id="gdpr"', 'id="payments"', 'id="contact"'):
        assert section in html, section
    # Facts the code relies on: rounded area, opt-in AI to Anthropic, no ads or selling, export and delete.
    for fact in ("about 1 km", "Anthropic", "no ads", "does not sell consumer health data", "Export my data",
                 "My Health My Data Act", "GDPR", "US billing addresses only"):
        assert fact in html, fact


def test_terms_cover_the_supporter_plan():
    html = page_text("terms")
    for fact in ("$3 a month or $24 a year", "$20 a year", "renews automatically", "Cancel any time",
                 "within 14 days", "US billing address", "isn't a charitable donation", "988"):
        assert fact in html, fact


def test_footer_links_privacy_health_data_and_terms():
    layout = (config.WEB_DIR / "js" / "layout.js").read_text(encoding="utf-8")
    for href in ('href="/privacy"', 'href="/privacy#health-data"', 'href="/terms"'):
        assert href in layout, href


@pytest.mark.parametrize("name", ["signin", "about"])
def test_signin_and_about_link_both_pages(name):
    html = page_text(name)
    assert 'href="/privacy"' in html and 'href="/terms"' in html


def test_no_gift_link_without_donation_url(client):
    assert client.get("/api/meta").get_json()["donation_url"] is None
    # The sections are hidden in the HTML until the page learns there is a link.
    for name in ("about", "settings"):
        html = page_text(name)
        start = html.index('id="support"')
        assert " hidden>" in html[start:html.index(">", start) + 1], name


def test_gift_link_shown_when_configured(tmp_path):
    url = "https://donate.stripe.com/test_abc123"
    client = make_app(tmp_path, DONATION_URL=url).test_client()
    assert client.get("/api/meta").get_json()["donation_url"] == url
    sign_in(client)
    for path in ("/about", "/settings"):
        assert "data-donate-link" in client.get(path).get_data(as_text=True), path


@pytest.mark.parametrize("bad", ["http://donate.example.com/x", "javascript:alert(1)", "donate.stripe.com/x"])
def test_donation_url_must_be_https(tmp_path, bad):
    with pytest.raises(ConfigError):
        make_app(tmp_path, DONATION_URL=bad)


def test_donation_url_from_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("DONATION_URL", "  https://ko-fi.example/moodbee  ")
    client = make_app(tmp_path).test_client()
    assert client.get("/api/meta").get_json()["donation_url"] == "https://ko-fi.example/moodbee"


def test_header_has_sign_in_and_create_account():
    layout = (config.WEB_DIR / "js" / "layout.js").read_text(encoding="utf-8")
    assert 'href="/signin">Sign in</a>' in layout
    assert 'href="/signin?new=1"><span class="site-header__long">Create account</span>' in layout
    assert '<span class="site-header__short">Sign up</span>' in layout
    signin = (config.WEB_DIR / "js" / "pages" / "signin.js").read_text(encoding="utf-8")
    assert '.get("new") === "1"' in signin and "Create your account" in signin
    assert "No password to remember" not in page_text("landing")
