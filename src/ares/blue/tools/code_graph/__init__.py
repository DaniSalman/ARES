"""The semantic application graph of the v2 arms (openspec add-blue-v2-budget-efficiency).

A graph of the application's routes, handlers, services, repositories, dtos, entities, guards
and config keys, built at run start from the workspace files only (through the tool layer),
refreshed as the model edits, and queried by ``graph_query``. It reports structure, never a
verdict.

Modules: ``model`` (the closed node and edge kinds), ``facts`` (what a collector reads off a
file), ``extract_python`` (``ast``), ``ts_collect`` (tree-sitter, the optional ``graph`` extra),
``extract_lexical`` (the regex fallback), ``conventions`` (framework knowledge, once),
``roles`` (role classification and guard naming), ``build`` (build, link, refresh) and
``queries`` (the six query kinds). It imports none of the case, oracle, retest or route-map
modules and is given nothing but the workspace handle.
"""
