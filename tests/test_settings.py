from __future__ import annotations

import os
from pathlib import Path

import pytest
from context_api.settings import Settings, SettingsError, normalise_base_path

PROD = {
    "ENVIRONMENT": "production",
    "CONTEXT_LAKE_DB": "/app/data/lake.sqlite3",
    "ECL_PORTAL_APP": "<owner>/ecl",
    "ECL_PORTAL_HEADER_PREFIX": "X-Portal-",
    "ECL_ORG_CONFIG": "/app/data/org.yaml",
}


def test_dev_defaults() -> None:
    s = Settings.from_env({})
    assert s.environment == "dev"
    assert s.db == ":memory:"
    assert s.auth_mode == "mock"
    assert s.seed == "demo"
    assert s.base_path == ""
    assert s.features == frozenset()
    assert s.org_config is None and s.runtime_dir is None


def test_production_defaults() -> None:
    s = Settings.from_env(PROD)
    assert s.auth_mode == "portal"
    assert s.seed == "none"
    assert s.portal_app == "<owner>/ecl"
    assert s.portal_prefix == "X-Portal-"


def test_production_requires_db() -> None:
    with pytest.raises(SettingsError, match="CONTEXT_LAKE_DB is required"):
        Settings.from_env({**PROD, "CONTEXT_LAKE_DB": ""})


def test_memory_db_refused_in_production() -> None:
    with pytest.raises(SettingsError, match=":memory:"):
        Settings.from_env({**PROD, "CONTEXT_LAKE_DB": ":memory:"})


def test_mock_refused_in_production() -> None:
    with pytest.raises(SettingsError, match="mock"):
        Settings.from_env({**PROD, "AUTH_MODE": "mock"})


def test_portal_requires_slug() -> None:
    env = {k: v for k, v in PROD.items() if k != "ECL_PORTAL_APP"}
    with pytest.raises(SettingsError, match="ECL_PORTAL_APP"):
        Settings.from_env(env)
    with pytest.raises(SettingsError, match="ECL_PORTAL_APP"):
        Settings.from_env({"AUTH_MODE": "portal"})


@pytest.mark.parametrize("prefix", [None, "", "  ", "-", "X-Portal", "X Portal-", "X-Portal:-", "X_Portal-", "x-", "X-Forwarded-"])
def test_portal_requires_a_header_prefix(prefix: str | None) -> None:
    """No default: a portal does not replace headers it does not know, so anybody could send them."""
    env = {k: v for k, v in PROD.items() if k != "ECL_PORTAL_HEADER_PREFIX"}
    with pytest.raises(SettingsError, match="ECL_PORTAL_HEADER_PREFIX"):
        Settings.from_env(env if prefix is None else {**env, "ECL_PORTAL_HEADER_PREFIX": prefix})
    assert Settings.from_env({**env, "AUTH_MODE": "entra_jwt"}).portal_prefix is None


def test_production_requires_an_org_file() -> None:
    with pytest.raises(SettingsError, match="ECL_ORG_CONFIG"):
        Settings.from_env({**PROD, "ECL_ORG_CONFIG": ""})


def test_module_mode_requires_a_module() -> None:
    with pytest.raises(SettingsError, match="ECL_SIGN_IN_MODULE"):
        Settings.from_env({**PROD, "AUTH_MODE": "module"})
    s = Settings.from_env({**PROD, "AUTH_MODE": "module", "ECL_SIGN_IN_MODULE": "firm.sso:create"})
    assert s.sign_in_module == "firm.sso:create"


def test_entra_jwt_needs_no_slug() -> None:
    assert Settings.from_env({**PROD, "AUTH_MODE": "entra_jwt", "ECL_PORTAL_APP": ""}).auth_mode == "entra_jwt"


@pytest.mark.parametrize(
    "key,value", [("ENVIRONMENT", "staging"), ("AUTH_MODE", "basic"), ("CONTEXT_LAKE_SEED", "if_empty")]
)
def test_invalid_values(key: str, value: str) -> None:
    with pytest.raises(SettingsError):
        Settings.from_env({key: value})


@pytest.mark.parametrize(
    "raw,expected",
    [(None, ""), ("", ""), ("/", ""), ("ecl", "/ecl"), ("/ecl", "/ecl"), ("/ecl/", "/ecl"), (" /a/b/ ", "/a/b")],
)
def test_base_path_normalisation(raw: str | None, expected: str) -> None:
    assert normalise_base_path(raw) == expected
    assert Settings.from_env({"ECL_BASE_PATH": raw or ""}).base_path == expected


def test_features_flag_parsing() -> None:
    assert Settings.from_env({**PROD, "ECL_FEATURES": "Agents, Beta"}).features == frozenset({"agents", "beta"})
    assert Settings.from_env({**PROD, "ECL_FEATURES": "agents"}).features == frozenset({"agents"})


def test_settings_error_is_value_error() -> None:
    assert issubclass(SettingsError, ValueError)


# -- what stops the app at start-up, in one line an operator can act on -----------------------------


def test_an_unusable_organisation_file_is_one_line(tmp_path: Path) -> None:
    from context_api.main import load_org

    bad = tmp_path / "org.yaml"
    for text, says in (("firm: [", "not valid YAML"), ("firm: {id: other}", "firm id must be")):
        bad.write_text(text)
        with pytest.raises(SettingsError, match=says) as raised:
            load_org(str(bad))
        assert "\n" not in str(raised.value) and str(bad) in str(raised.value)
    with pytest.raises(SettingsError, match="No such file"):
        load_org(str(tmp_path / "missing.yaml"))


def test_slips_in_the_organisation_file_are_pointed_out(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from context_api.hierarchies import main

    file = tmp_path / "org.yaml"
    file.write_text(
        "firm: {id: firm, name: Invented Partners}\n"
        "units:\n  - {id: bu-a, kind: bu, parent: firm}\n"
        "  - {id: t, kind: team, parent: bu-a, member: [x@firm.example], members: [ana@firm.example, bne@firm.example]}\n"
        "identities:\n  - {email: ana@firm.example}\n  - {email: ben@firm.example}\n"
    )
    assert main(["check", str(file)]) == 0
    said = capsys.readouterr().out
    assert "unit 't': 'member' is not a setting" in said
    assert "bne@firm.example has access but no entry" in said and "ana@firm.example has" not in said


def test_a_web_app_built_for_another_path_is_refused(tmp_path: Path) -> None:
    from context_api.main import check_web_build

    page = tmp_path / "index.html"
    page.write_text('<script type="module" src="/ecl/assets/index-1.js"></script>')
    check_web_build(Settings(environment="production", base_path="/ecl"), page)
    check_web_build(Settings(environment="production", base_path="/ecl"), tmp_path / "none.html")
    with pytest.raises(SettingsError, match="built for /ecl"):
        check_web_build(Settings(environment="production", base_path="/wiki"), page)


@pytest.mark.skipif(not hasattr(os, "getuid"), reason="POSIX permissions")
def test_a_folder_the_app_cannot_write_is_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from context_api.main import check_folder

    settings = Settings(db=str(tmp_path / "lake.sqlite3"))
    check_folder(settings)
    monkeypatch.setattr(os, "access", lambda *_: False)
    with pytest.raises(SettingsError, match=f"not writable by uid {os.getuid()}"):
        check_folder(settings)


def test_a_wrong_app_name_is_logged_once(caplog: pytest.LogCaptureFixture) -> None:
    from context_api.auth import read_portal_identity

    for _ in range(3):
        assert read_portal_identity({"X-Portal-Email": "ana@firm.example", "X-Portal-App": "firm/wiki"}, "firm/ecl", "X-Portal-") is None
    assert [r.getMessage() for r in caplog.records] == ["Refused: the portal sent X-Portal-App 'firm/wiki' but ECL_PORTAL_APP is 'firm/ecl'"]
