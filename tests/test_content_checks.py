from context_core.content_checks import find_secrets


def test_clean_text():
    assert find_secrets("Use £4.2m and 4.5x formatting for all memos.") == []
    assert find_secrets("") == []


def test_detects_secrets_without_echoing():
    samples = [
        "key AKIAIOSFODNN7EXAMPLE here",
        "token ghp_" + "a" * 36,
        "github_pat_" + "B" * 30,
        "jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdEFGH",
        "-----BEGIN RSA PRIVATE KEY-----",
        "password=hunter22",
        "pwd: 'sw0rdfish'",
        "postgres://admin:s3cret@db.internal:5432/x",
        "ecl_" + "x1" * 12,
    ]
    for text in samples:
        reasons = find_secrets(text)
        assert reasons, text
        for r in reasons:
            assert "AKIAIOSFODNN7EXAMPLE" not in r and "hunter22" not in r and "s3cret" not in r
