import re

from calendar_service import identify, read


def test_minimax_m4_exact_identity():
    assert identify("MiniMax M4: The Intelligence Frontier Under Compute Constraints") == ("MiniMax", "MiniMax M4")
    for title in (
        "Forge V2.0: Cluster-Scale Agentic RL Systems",
        "MiniMax H3 Family",
        "MiniMax M3.1 Flash",
        "MiniMax M4-Flash",
    ):
        assert identify(title, "MiniMax") == ("MiniMax", None)


def test_minimax_source_targets_model_announcement_paths():
    source = next(s for s in read("sources.json") if s["id"] == "minimax-research")
    assert source["official"] and source["domains"] == ["minimax.io"]
    for url in ("https://www.minimax.io/blog/m4", "https://www.minimax.io/blog/m4/"):
        assert re.search(source["path_pattern"], url)
    for url in ("https://www.minimax.io/blog/forge-v2", "https://www.minimax.io/blog/m3-1-flash"):
        assert not re.search(source["path_pattern"], url)
