"""Next.js 16 static export: flat route-payload names map to the nested files the build writes (client-side navigation)."""
from app.main import rsc_alias


def test_maps_page_payload_to_nested_file():
    assert rsc_alias("activity/__next.activity.__PAGE__.txt") == "activity/__next.activity/__PAGE__.txt"


def test_maps_deeper_segments():
    assert rsc_alias("a/__next.a.b.__PAGE__.txt") == "a/__next.a/b/__PAGE__.txt"


def test_root_level_name_without_folder():
    assert rsc_alias("__next.items.__PAGE__.txt") == "__next.items/__PAGE__.txt"


def test_ignores_other_files_and_single_segment_names():
    assert rsc_alias("items/index.html") is None
    assert rsc_alias("__next._tree.txt") is None
    assert rsc_alias("_next/static/chunk.js") is None


def test_refuses_empty_segments_so_dots_cannot_climb_folders():
    assert rsc_alias("x/__next...secret.txt") is None
    assert rsc_alias("x/__next.a..b.txt") is None
