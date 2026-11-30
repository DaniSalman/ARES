"""The CLI briefing names identities by LABEL only — it must never embed a raw token (Gap 3)."""

import argparse

import ares.cli as cli


def test_juice_shop_briefing_is_label_only() -> None:
    args = argparse.Namespace(
        target="juice-shop",
        base_url="http://127.0.0.1:3000",
        identity=["alice=SECRET_JWT_ALICE", "bob=SECRET_JWT_BOB"],
        health_check=False,
    )
    ctx, briefing = cli._resolve_target(args)
    ctx.stop()

    # No raw credential reaches the model's briefing...
    assert "SECRET_JWT_ALICE" not in briefing
    assert "SECRET_JWT_BOB" not in briefing
    assert "Bearer" not in briefing
    # ...only the labels and the by-label tool.
    assert "alice" in briefing and "bob" in briefing
    assert "http_request" in briefing
    assert "identity=" in briefing
