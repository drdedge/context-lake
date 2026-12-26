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


def test_modern_keys_are_found_and_plain_sentences_are_not():
    mixed, digits = "A1b2C3d4E5f6G7h8I9j0K1l2M3n4", "9f8e7d6c5b4a39281706f5e4d3c2b1a0"
    keys = [
        "sk-proj-" + mixed, "sk-ant-api03-" + mixed, "xoxb-" + "123456789012-abcdef", "hf_" + mixed + "abcd", "glpat-" + mixed[:20],
        "AIza" + "SyA1234567890abcdefghijklmnopqrstuv", "lsv2_pt_" + digits, "AccountKey=" + "abcdEFGH12" * 5 + "==",
        "aws_secret_access_key = " + "wJalrXUtn/" * 4, "api_key = " + digits, "Authorization: Bearer " + digits, "The shared login password is Hunter2!",
        "client secret: 0f8fad5b-d9cb-469f-a165-70867728950e",
    ]
    for text in keys:
        assert find_secrets(text), text[:12]
    fine = [
        "The password is rotated every 90 days", "The password is SHA256-hashed", "API key: ask the platform team",
        "api_key: LAKE_API_KEY_2024_PROD", "access key: https://vault.example/path/2024", "Bearer bonds XS1234567890 are held",
        "Client secret: rotate by 2027-01-15", "The bearer bond-register-2023-final.xlsx is on SharePoint", "xoxo-2024-holiday-party.pdf",
        "Client key: 550e8400-e29b-41d4-a716-446655440000", "access-key: 12345678901234567890", "The API token: 20240131fundreportingpack", "sk-learn-pipelines-for-credit-2024-report", "The API token is in the vault at kv/prod/lake-2024",
    ]
    for text in fine:
        assert not find_secrets(text), text


def test_a_long_text_made_to_be_slow_is_checked_quickly():
    from time import perf_counter

    start = perf_counter()
    for text in ("sk-" * 60_000, "token: " + "a1" * 50_000, "password is " * 10_000, "SG." * 30_000):
        find_secrets(text)
    assert perf_counter() - start < 5
