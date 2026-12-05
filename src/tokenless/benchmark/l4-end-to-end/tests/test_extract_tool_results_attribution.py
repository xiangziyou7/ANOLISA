# Copyright 2026 Alibaba Cloud
# Licensed under the Apache License, Version 2.0.

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "assets" / "scripts" / "extract_tool_results.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("extract_tool_results_attr", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_attribution_does_not_match_unlisted_longer_instance_prefix() -> None:
    module = _load_module()
    attr = module.Attribution(["django__django-1315"], None)
    assert attr.instance_of("django__django-1315") == "django__django-1315"
    assert attr.instance_of("django__django-1315-deadbeef") == "django__django-1315"
    assert attr.instance_of("openclaw-django__django-1315-deadbeef") == "django__django-1315"
    assert attr.instance_of("swebench-django__django-1315-deadbeef") == "django__django-1315"
    assert attr.instance_of(".openclaw-swebench-django__django-1315-deadbeef") == "django__django-1315"
    assert attr.instance_of("django__django-13158-deadbeef") == "unknown"
    assert attr.instance_of("django__django-13158") == "unknown"
    assert attr.instance_of("mydjango__django-1315-deadbeef") == "unknown"
    assert attr.instance_of("my-django__django-1315-deadbeef") == "unknown"
    assert attr.instance_of("openclaw-my-django__django-1315-deadbeef") == "unknown"
    assert attr.instance_of("django__django-1315-not-a-digest") == "unknown"


def test_attribution_prefers_exact_longer_id_when_both_listed() -> None:
    module = _load_module()
    attr = module.Attribution(["django__django-1315", "django__django-13158"], None)
    assert attr.instance_of("django__django-1315-deadbeef") == "django__django-1315"
    assert attr.instance_of("django__django-13158-deadbeef") == "django__django-13158"
    assert attr.instance_of("django__django-131589-deadbeef") == "unknown"


def test_attribution_prefers_full_id_with_wrapper_like_org() -> None:
    module = _load_module()
    attr = module.Attribution(["django__django-1315", "openclaw-django__django-1315"], None)
    assert attr.instance_of("openclaw-django__django-1315-deadbeef") == "openclaw-django__django-1315"


def test_attribution_matches_calls_from_full_profile_names(tmp_path: Path) -> None:
    module = _load_module()
    for profile, call in (
        ("django__django-1315", "call-exact"),
        (".openclaw-swebench-django__django-1315-deadbeef", "call-wrapped"),
        ("my-django__django-1315-deadbeef", "call-unlisted"),
    ):
        directory = tmp_path / profile
        directory.mkdir()
        (directory / "transcript.jsonl").write_text(f'{{"id":"{call}"}}\n', encoding="utf-8")

    attr = module.Attribution(["django__django-1315"], tmp_path)
    assert attr.instance_of_call("call-exact") == "django__django-1315"
    assert attr.instance_of_call("call-wrapped") == "django__django-1315"
    assert attr.instance_of_call("call-unlisted") == "unknown"
