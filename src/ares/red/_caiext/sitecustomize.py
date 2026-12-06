"""sitecustomize: auto-imported by CPython at interpreter startup when this
directory is on ``PYTHONPATH``.

When (and only when) ``ARES_CAI_REGISTER == "1"``, it registers the first-class
``exploit_sqli`` tool into CAI's ``TOOL_REGISTRY`` under the "exploitation" and
"web" categories, so that with ``CAI_TOOL_REGISTRY_AUTO=true`` the redteam agent
picks it up as a first-class tool. Everything is wrapped in try/except so a stray
``PYTHONPATH`` or any import failure can NEVER break interpreter / CAI startup.
"""

import os

if os.environ.get("ARES_CAI_REGISTER") == "1":
    try:
        import sys

        # Make exploit_tool importable even if only this file's dir is on sys.path
        # (sitecustomize must work standalone, regardless of how it was found).
        _here = os.path.dirname(os.path.realpath(__file__))
        if _here not in sys.path:
            sys.path.insert(0, _here)

        from cai.tool_registry import TOOL_REGISTRY
        from exploit_tool import exploit_sqli

        TOOL_REGISTRY.register("exploit_sqli", exploit_sqli, ["exploitation", "web"])
    except Exception:
        # Never break startup; a failed registration simply leaves CAI as-is.
        pass


if os.environ.get("ARES_CAI_TRIM") == "1":
    # Independent, separately-gated option: TRIM the redteam agent's in-memory
    # tool list down to a focused set so irrelevant tools (remote capture, SSH,
    # google-dork, execute_code, fetch_url, web_request_framework, csv-verify,
    # cli-command, null) stop diluting tool-selection on a web-API target. We do
    # this by wrapping CAI's agent factory AT RUNTIME from our own sitecustomize
    # - NO CAI file is edited, no fork. exploit_sqli (and generic_linux_command)
    # are ALWAYS retained; if for any reason exploit_sqli is not present in the
    # built agent, the trim is skipped entirely so we can never lose it.
    try:
        import sys as _sys

        _here = os.path.dirname(os.path.realpath(__file__))
        if _here not in _sys.path:
            _sys.path.insert(0, _here)

        from cai.agents import factory as _factory

        # Focused keep-set (by tool .name). generic_linux_command stays (recon /
        # curl), exploit_sqli stays (our capability), plus the reasoning/planning/
        # reporting tools. Everything else is dropped.
        _KEEP = {
            "generic_linux_command",
            "exploit_sqli",
            "think",
            "thought",
            "write_key_findings",
            "read_key_findings",
            "Todo_list",
        }
        _MUST_RETAIN = "exploit_sqli"

        _orig_get_factory = _factory.get_agent_factory

        def _trimming_get_agent_factory(agent_name):
            _f = _orig_get_factory(agent_name)

            def _factory_wrapper(*args, **kwargs):
                agent = _f(*args, **kwargs)
                try:
                    tools = getattr(agent, "tools", None)
                    if tools:
                        kept = [t for t in tools if getattr(t, "name", None) in _KEEP]
                        kept_names = {getattr(t, "name", None) for t in kept}
                        # Only apply the trim if our tool survived the filter;
                        # otherwise leave the agent untouched (never lose it).
                        if _MUST_RETAIN in kept_names and kept:
                            agent.tools = kept
                except Exception:
                    pass
                return agent

            return _factory_wrapper

        _factory.get_agent_factory = _trimming_get_agent_factory
    except Exception:
        # Never break startup; a failed patch simply leaves CAI's tools as-is.
        pass


# Cap LiteLLM's per-request timeout so a dead/half-open socket fails fast and the
# agent can retry/continue, instead of wedging the whole run (ADR-0024). CAI/
# LiteLLM set no request timeout by default; the engine forwards ARES_RED_LLM_
# TIMEOUT (seconds) into the container for us to apply here. The engine-side
# stall watchdog remains the guaranteed backstop if a provider ignores this.
_llm_timeout = os.environ.get("ARES_RED_LLM_TIMEOUT")
if _llm_timeout:
    try:
        _t = float(_llm_timeout)
        if _t > 0:
            import litellm

            # Global default applied to completion() calls that pass no timeout.
            litellm.request_timeout = _t
            # Belt-and-braces: some LiteLLM paths read these module globals.
            for _attr in ("timeout", "api_request_timeout"):
                if hasattr(litellm, _attr):
                    setattr(litellm, _attr, _t)
    except Exception:
        # A missing/odd litellm must never break CAI startup; the watchdog covers
        # the hang either way.
        pass
