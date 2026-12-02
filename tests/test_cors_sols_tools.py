"""sols.tools (the live school site) must be allowed to call the Nigri login routes from the browser."""
import app as app_module


def _preflight(path, origin):
    client = app_module.app.test_client()
    return client.options(path, headers={
        "Origin": origin,
        "Access-Control-Request-Method": "PUT",
        "Access-Control-Request-Headers": "authorization,content-type",
    })


def test_sols_tools_allowed_for_nigri_login_and_courses():
    for path in ("/nigri-login", "/nigri-courses"):
        for origin in ("https://sols.tools", "https://www.sols.tools"):
            res = _preflight(path, origin)
            assert res.headers.get("Access-Control-Allow-Origin") == origin, (path, origin)


def test_unknown_origin_not_allowed_for_nigri_login():
    res = _preflight("/nigri-login", "https://evil.example")
    assert res.headers.get("Access-Control-Allow-Origin") is None
