"""Live wiring for the review-first loop against the operator's real services (R09).

This package is the *concrete* counterpart to the offline fakes the game tests
use: it authenticates to a running ARTEX, prepares the ClassMate application from
the operator's ZIP, builds/serves candidates in Docker, and assembles the real
:class:`~ares.game.driver.CampaignDriver` behind the live console
(:mod:`ares.app.campaign_session`). Everything secret (ARTEX password, LLM keys)
is read from the environment at launch — never hard-coded, never committed.

Nothing here weakens the scope guard or the four-axis honesty rules; it only
supplies real transports where the offline fakes stood in.
"""
