"""Unit tests for include_custom / exclude_custom: selecting contracts by their content."""

from __future__ import annotations

from pathlib import Path

import pytest

from contract_checker.utils.content_filter import ContentFilter, is_selected, parse_content_filters
from contract_checker.utils.contract_utils import load_contracts, parse_content_filters_config

CONTRACT = {
    "info": {"status": "active", "deprecated": False, "version": 1},
    "tags": ["legacy", "finance"],
    "models": {"orders": {"type": "table"}, "lines": {"type": "view"}},
    "servers": [{"type": "bigquery"}, {"type": "s3"}],
}


def _filter(field: str, *values: object) -> ContentFilter:
    return ContentFilter(field=field, values=values)


class TestMatches:
    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("info.status", "active"),  # scalar
            ("tags", "legacy"),  # item of a list
            ("models.*.type", "view"),  # wildcard over a mapping
            ("servers.type", "s3"),  # plain segment applied to each list item
            ("servers.*.type", "bigquery"),  # wildcard over a list
            ("info.deprecated", False),  # boolean
            ("info.version", 1),  # number
        ],
    )
    def test_matches(self, field: str, value: object) -> None:
        assert _filter(field, value).matches(CONTRACT)

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("info.status", "Active"),  # exact, case-sensitive
            ("info.missing", "active"),  # absent field never matches
            ("tags", "legacy, finance"),  # not the list as a whole
            ("info.deprecated", 0),  # a bool never equals a number
            ("info.version", "1"),  # nor a string a number
        ],
    )
    def test_does_not_match(self, field: str, value: object) -> None:
        assert not _filter(field, value).matches(CONTRACT)

    def test_any_of_several_values(self) -> None:
        assert _filter("info.status", "proposed", "active").matches(CONTRACT)


class TestIsSelected:
    def test_no_filters_selects_everything(self) -> None:
        assert is_selected(CONTRACT, [], [])

    def test_include_needs_one_match(self) -> None:
        assert is_selected(CONTRACT, [_filter("info.status", "retired"), _filter("tags", "finance")], [])
        assert not is_selected(CONTRACT, [_filter("info.status", "retired")], [])

    def test_exclude_wins_over_include(self) -> None:
        assert not is_selected(CONTRACT, [_filter("info.status", "active")], [_filter("tags", "legacy")])


class TestParseContentFilters:
    def test_absent(self) -> None:
        assert parse_content_filters(None, "exclude_custom") == []

    def test_scalar_and_list_values(self) -> None:
        raw = [{"field": "tags", "value": "legacy"}, {"field": "info.status", "value": ["active", "proposed"]}]
        assert parse_content_filters(raw, "include_custom") == [
            _filter("tags", "legacy"),
            _filter("info.status", "active", "proposed"),
        ]

    @pytest.mark.parametrize(
        ("raw", "message"),
        [
            ({"field": "tags", "value": "legacy"}, "must be a list"),
            (["tags"], "exactly the keys 'field' and 'value'"),
            ([{"field": "tags"}], "exactly the keys 'field' and 'value'"),
            ([{"field": "tags", "value": "x", "values": "y"}], "exactly the keys 'field' and 'value'"),
            ([{"field": "", "value": "x"}], "non-empty string"),
            ([{"field": "tags", "value": None}], "string, number or boolean"),
            ([{"field": "tags", "value": []}], "string, number or boolean"),
            ([{"field": "tags", "value": {"a": 1}}], "string, number or boolean"),
        ],
    )
    def test_malformed_is_rejected(self, raw: object, message: str) -> None:
        with pytest.raises(ValueError, match=message):
            parse_content_filters(raw, "exclude_custom")

    def test_config_string_form_has_no_filters(self) -> None:
        assert parse_content_filters_config({"data_contracts_path": "./c/"}) == ([], [])

    def test_config_mapping_form(self) -> None:
        cfg = {"data_contracts_path": {"path": "./c/", "exclude_custom": [{"field": "tags", "value": "legacy"}]}}
        assert parse_content_filters_config(cfg) == ([], [_filter("tags", "legacy")])


def _write(directory: Path, name: str, status: str, tags: str = "[]") -> Path:
    path = directory / name
    path.write_text(f"dataContractSpecification: 1.1.0\ninfo:\n  title: T\n  status: {status}\ntags: {tags}\n")
    return path


class TestLoadContracts:
    def test_filters_a_directory(self, tmp_path: Path) -> None:
        _write(tmp_path, "active.yaml", "active")
        _write(tmp_path, "legacy.yaml", "active", "[legacy]")
        _write(tmp_path, "retired.yaml", "retired")
        loaded = load_contracts(
            tmp_path,
            contract_specification="dcs",
            include_custom=[_filter("info.status", "active")],
            exclude_custom=[_filter("tags", "legacy")],
        )
        assert [c.contract_path.name for c in loaded.contracts] == ["active.yaml"]

    def test_single_file_is_always_checked(self, tmp_path: Path) -> None:
        path = _write(tmp_path, "legacy.yaml", "active", "[legacy]")
        loaded = load_contracts(path, contract_specification="dcs", exclude_custom=[_filter("tags", "legacy")])
        assert [c.contract_path.name for c in loaded.contracts] == ["legacy.yaml"]

    def test_unloadable_file_is_still_reported(self, tmp_path: Path) -> None:
        (tmp_path / "broken.yaml").write_text("info: [unclosed\n")
        loaded = load_contracts(tmp_path, contract_specification="dcs", exclude_custom=[_filter("tags", "legacy")])
        assert [Path(r.contract_file).name for r in loaded.failed_reports] == ["broken.yaml"]

    def test_warns_when_everything_is_filtered_out(self, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
        _write(tmp_path, "a.yaml", "retired")
        loaded = load_contracts(
            tmp_path, contract_specification="dcs", include_custom=[_filter("info.status", "active")]
        )
        assert loaded.contracts == []
        assert "include_custom/exclude_custom filtered out ALL 1 loaded contracts" in caplog.text
