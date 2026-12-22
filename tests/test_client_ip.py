"""On Render the visitor's address comes from Cloudflare's CF-Connecting-IP, not the fakeable X-Forwarded-For."""
from flask import request

from app import ClientIPFromCloudflare, create_app


def _seen_ip(headers, env="production"):
    app = create_app({"TESTING": True, "MOODBEE_ENV": env, "SECRET_KEY": "x" * 64,
                      "SQLALCHEMY_DATABASE_URI": "sqlite://"})

    @app.get("/__ip")
    def ip():
        return request.remote_addr

    return app.test_client().get("/__ip", headers=headers, environ_base={"REMOTE_ADDR": "10.1.1.1"}).text


def test_cloudflare_header_wins_over_faked_forwarded_for():
    assert _seen_ip({"X-Forwarded-For": "6.6.6.6", "CF-Connecting-IP": "203.0.113.7"}) == "203.0.113.7"


def test_garbage_cloudflare_header_is_ignored():
    assert _seen_ip({"X-Forwarded-For": "198.51.100.2", "CF-Connecting-IP": "not-an-ip"}) == "198.51.100.2"


def test_middleware_sets_remote_addr_only_for_valid_ips():
    seen = {}
    mw = ClientIPFromCloudflare(lambda environ, start: seen.setdefault("ip", environ["REMOTE_ADDR"]))
    mw({"REMOTE_ADDR": "10.0.0.1", "HTTP_CF_CONNECTING_IP": "2001:db8::1"}, None)
    assert seen["ip"] == "2001:db8::1"
