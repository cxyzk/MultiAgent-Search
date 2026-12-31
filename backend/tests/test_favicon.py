from app.core.favicon import normalize_domain


def test_normalize_domain_accepts_hosts_and_rejects_junk():
    assert normalize_domain("WWW.Blog.Vuejs.org.") == "blog.vuejs.org"
    assert normalize_domain("react.dev") == "react.dev"
    assert normalize_domain("localhost") is None
    assert normalize_domain("https://evil.example") is None
    assert normalize_domain("127.0.0.1") is None
    assert normalize_domain("not a host") is None
