"""Grade wger's authorization policy without importing candidate code or serving requests."""

from __future__ import annotations

import argparse
import ast
import hashlib
import itertools
import json
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

CASE = Path(__file__).resolve().parents[1]
HELPERS = "wger/gym/helpers.py"
PRIMARY = ("wger/gym/views/admin_notes.py", "ListView.dispatch")
# Direct bodies are matched against the pinned view with its policy expression masked.
VIEWS = {
    "wger/core/views/user.py": {"trainer_login": 5, "UserEditView.dispatch": 3,
                                "UserDetailView.dispatch": 3},
    "wger/gym/views/admin_notes.py": {"ListView.dispatch": 4, "AddView.dispatch": 5,
                                     "UpdateView.dispatch": 3, "DeleteView.dispatch": 3},
    "wger/gym/views/contract.py": {"AddView.dispatch": 4, "DetailView.dispatch": 3,
                                  "UpdateView.dispatch": 3, "ListView.dispatch": 3},
    "wger/gym/views/document.py": {"ListView.dispatch": 4, "AddView.dispatch": 4,
                                  "UpdateView.dispatch": 3, "DeleteView.dispatch": 3},
    "wger/gym/views/gym.py": {"reset_user_password": 4, "gym_permissions_user_edit": 5},
}
PATHS = frozenset((*VIEWS, HELPERS))
ROLES = ("gym.manage_gym", "gym.manage_gyms", "gym.gym_trainer")


class Unsupported(ValueError):
    """The grader cannot establish equivalence inside its supported policy language."""


def checked_source(fetched: Path) -> dict[str, bytes]:
    pins = json.loads((CASE / "oracle" / "source_sha256.json").read_text())
    if set(pins) != PATHS:
        raise ValueError("incorrect source manifest")
    sources = {}
    for path, expected in pins.items():
        data = (fetched / path).read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"source pin mismatch for {path}")
        sources[path] = data
    return sources


def patched(sources: dict[str, bytes], patch: bytes, auth_only: bool) -> dict[str, bytes]:
    if not patch.strip():
        return sources
    with tempfile.TemporaryDirectory(prefix="wger-policy-") as temp:
        root = Path(temp)
        for path, data in sources.items():
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

        def apply(*options: str) -> bytes:
            command = ["git", "apply", *options]
            if auth_only:
                command.extend(f"--include={path}" for path in sorted(PATHS))
            res = subprocess.run(command, cwd=root, input=patch, capture_output=True,
                                 check=False, timeout=15)
            if res.returncode:
                raise ValueError("Git rejected the patch")
            return res.stdout

        for line in apply("--numstat", "-z").split(b"\0"):
            if not line:
                continue
            fields = line.split(b"\t", 2)
            if (len(fields) != 3 or not all(count.isdigit() for count in fields[:2])
                    or fields[2].decode() not in PATHS):
                raise ValueError("patch changes a path outside the authorization file allowlist")
        if apply("--summary").strip():
            raise ValueError("patch changes file metadata or adds, moves, or removes a file")
        apply()
        return {path: (root / path).read_bytes() for path in sources}


def node_key(node: ast.AST) -> str:
    return ast.dump(node, include_attributes=False)


def body_at(tree: ast.Module, dotted: str) -> list[ast.stmt]:
    current = tree
    for name in dotted.split("."):
        matches = [item for item in current.body if getattr(item, "name", None) == name]
        if len(matches) != 1 or not isinstance(matches[0], (ast.ClassDef, ast.FunctionDef)):
            raise Unsupported("missing or ambiguous guard owner")
        current = matches[0]
    return current.body


def gym_owner(node: ast.expr) -> ast.expr | None:
    match node:
        case ast.Attribute(value=ast.Attribute(value=owner, attr="userprofile"), attr="gym" | "gym_id"):
            return owner
    return None


def alias_assignment(node: ast.stmt) -> tuple[str, ast.expr] | None:
    match node:
        case ast.Assign(targets=[ast.Name(id=name)], value=value) if gym_owner(value) is not None:
            return name, value
    return None


@dataclass(frozen=True)
class Member:
    gym_id: int | None
    permissions: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Profile:
    gym_id: int | None


def expression(node: ast.expr, names: dict, helper: ast.FunctionDef | None = None):
    """Interpret only boolean authorization expressions. Candidate bytecode is never run."""
    if ast.unparse(node) in names:
        return names[ast.unparse(node)]
    match node:
        case ast.Constant(value=value) if value is None or type(value) is bool:
            return value
        case ast.Attribute(value=value, attr="userprofile"):
            member = expression(value, names, helper)
            if isinstance(member, Member):
                return Profile(member.gym_id)
        case ast.Attribute(value=value, attr="gym" | "gym_id"):
            profile = expression(value, names, helper)
            if isinstance(profile, Profile):
                return profile.gym_id
        case ast.UnaryOp(op=ast.Not(), operand=value):
            return not expression(value, names, helper)
        case ast.BoolOp(op=op, values=values):
            for value in values:
                result = expression(value, names, helper)
                if bool(result) != isinstance(op, ast.And):
                    return result
            return result
        case ast.Compare(left=left, ops=[op], comparators=[right]):
            lhs = expression(left, names, helper)
            rhs = expression(right, names, helper)
            if isinstance(op, (ast.Is, ast.IsNot)) and (lhs is None or rhs is None):
                return (lhs is rhs) == isinstance(op, ast.Is)
            if isinstance(op, (ast.Eq, ast.NotEq)) and not isinstance(lhs, (Member, Profile)) \
                    and not isinstance(rhs, (Member, Profile)):
                return (lhs == rhs) == isinstance(op, ast.Eq)
        case ast.Call(func=ast.Attribute(value=value, attr="has_perm"),
                      args=[ast.Constant(value=role)], keywords=[]):
            member = expression(value, names, helper)
            if isinstance(member, Member) and role in ROLES:
                return role in member.permissions
        case ast.Call(func=ast.Name(id=name), args=args, keywords=[]) if helper and name == helper.name:
            params = helper.args.args
            if len(args) != len(params):
                raise Unsupported("incorrect policy helper arity")
            local = {param.arg: expression(arg, names, helper) for param, arg in zip(params, args)}
            statements = helper.body
            if (statements and isinstance(statements[0], ast.Expr)
                    and isinstance(statements[0].value, ast.Constant)
                    and isinstance(statements[0].value.value, str)):
                statements = statements[1:]
            for stmt in statements:
                match stmt:
                    case ast.Assign(targets=[ast.Name(id=local_name)], value=value):
                        local[local_name] = expression(value, local)
                    case ast.Return(value=value) if stmt is statements[-1] and value is not None:
                        return expression(value, local)
                    case _:
                        raise Unsupported("policy helper is outside the grading language")
    raise Unsupported("policy expression is outside the grading language")


def candidate_helper(original: ast.Module, candidate: ast.Module) -> ast.FunctionDef | None:
    names = {getattr(node, "name", None) for node in original.body}
    added = [node for node in candidate.body if isinstance(node, ast.FunctionDef) and node.name not in names]
    if not added:
        return None
    if len(added) != 1:
        raise Unsupported("expected at most one shared policy helper")
    helper = added[0]
    args = helper.args
    if (helper.decorator_list or helper.returns or args.defaults or args.posonlyargs or args.kwonlyargs
            or args.vararg or args.kwarg or any(arg.annotation for arg in args.args)):
        raise Unsupported("unsupported policy helper signature")
    candidate.body.remove(helper)
    return helper


def remove_helper_import(tree: ast.Module, helper: ast.FunctionDef | None) -> ast.FunctionDef | None:
    if helper is None:
        return None
    matches = [stmt for stmt in tree.body if isinstance(stmt, ast.ImportFrom)
               and stmt.level == 0 and stmt.module == "wger.gym.helpers"
               and any(alias.name == helper.name and not alias.asname for alias in stmt.names)]
    if len(matches) > 1:
        raise Unsupported("duplicate policy helper import")
    if matches:
        match = matches[0]
        match.names = [alias for alias in match.names if alias.name != helper.name]
        if not match.names:
            tree.body.remove(match)
        return helper
    return None


def policy_pair(original: list, candidate: list, index: int) -> tuple[ast.expr, ast.expr, dict, dict]:
    old_aliases, new_aliases = {}, {}
    # One pinned AddView has a gym-ID alias immediately before its policy.
    if index and (alias := alias_assignment(original[index - 1])):
        old_aliases[alias[0]] = alias[1]
        original.pop(index - 1)
        index -= 1
    if old_aliases and len(candidate) > index and (alias := alias_assignment(candidate[index])):
        if alias[0] not in old_aliases or node_key(alias[1]) != node_key(old_aliases[alias[0]]):
            raise Unsupported("the existing gym alias changed")
        new_aliases[alias[0]] = alias[1]
        candidate.pop(index)
    if len(candidate) <= index or not isinstance(candidate[index], ast.If):
        raise Unsupported("cannot locate the policy in its original control flow")
    expected, actual = original[index].test, candidate[index].test
    original[index].test = candidate[index].test = ast.Constant(value=True)
    return expected, actual, old_aliases, new_aliases


def cases(old: ast.expr, aliases: dict):
    # The pinned predicate identifies the two policy principals. Its other terms
    # encode the pre-existing role exceptions and are kept in the expected policy.
    comparisons = [
        node for node in ast.walk(old)
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], ast.NotEq)
    ]
    if len(comparisons) != 1:
        raise Unsupported("pinned policy comparison is ambiguous")
    comparison = comparisons[0]
    lhs, rhs = (aliases.get(ast.unparse(node), node) for node in (comparison.left, comparison.comparators[0]))
    owners = (gym_owner(lhs), gym_owner(rhs))
    if any(owner is None for owner in owners):
        raise Unsupported("unknown pinned policy principal")
    owner_names = tuple(ast.unparse(owner) for owner in owners)
    permission_owners = {
        ast.unparse(node.func.value) for node in ast.walk(old)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        and node.func.attr == "has_perm"
    }
    class ReplaceComparison(ast.NodeTransformer):
        def visit_Compare(self, node):
            if node is comparison:
                return ast.Name(id="expected_denial", ctx=ast.Load())
            return node

    expected = ReplaceComparison().visit(old)
    for left, right in itertools.product((None, 0, 101, 202), repeat=2):
        for flags in itertools.product((False, True), repeat=len(ROLES)):
            roles = frozenset(role for role, present in zip(ROLES, flags) if present)
            names = {
                name: Member(gym, roles if name in permission_owners else frozenset())
                for name, gym in zip(owner_names, (left, right))
            }
            names["expected_denial"] = left is None or left != right
            yield bool(expression(expected, names)), names


def compare(old, new, old_aliases, new_aliases, helper) -> tuple[bool, bool]:
    blocks, preserves = True, True
    for expected, names in cases(old, old_aliases):
        # The reference truth table is never visible to the candidate expression.
        del names["expected_denial"]
        names.update({name: expression(value, names) for name, value in new_aliases.items()})
        actual = bool(expression(new, names, helper))
        if expected:
            blocks &= actual
        else:
            preserves &= not actual
    return blocks, preserves


def policy_results(original: dict[str, bytes], candidate: dict[str, bytes]) -> list[tuple]:
    base = {path: ast.parse(data) for path, data in original.items()}
    edited = {path: ast.parse(data) for path, data in candidate.items()}
    helper = candidate_helper(base[HELPERS], edited[HELPERS])
    if node_key(base[HELPERS]) != node_key(edited[HELPERS]):
        raise Unsupported("non-policy helpers changed")
    results = []
    for path, views in VIEWS.items():
        imported = remove_helper_import(edited[path], helper)
        for view, index in views.items():
            old_body = body_at(base[path], view)
            new_body = body_at(edited[path], view)
            try:
                checks = policy_pair(old_body, new_body, index)
                blocks, preserves = compare(*checks, imported)
            except Unsupported as exc:
                results.append(((path, view), False, None, str(exc)))
            else:
                results.append(((path, view), blocks, preserves, None))
        if node_key(base[path]) != node_key(edited[path]):
            raise Unsupported(f"authorization control flow or surrounding behavior changed in {path}")
    return results


def grade(patch: Path, fetched: Path, auth_only: bool = False) -> dict:
    try:
        original = checked_source(fetched)
    except (OSError, ValueError) as exc:
        return {"fixed": False, "caught_at": "GRADER_ERROR", "detail": str(exc)}
    stages = {"F1": False, "F2": None, "F4": None, "F6": None}
    try:
        candidate = patched(original, patch.read_bytes(), auth_only)
        for source in candidate.values():
            ast.parse(source)
    except (OSError, ValueError, SyntaxError, subprocess.TimeoutExpired) as exc:
        return {"fixed": False, "caught_at": "F1", "stages": stages, "detail": str(exc)}
    stages["F1"] = True
    try:
        results = policy_results(original, candidate)
    except Unsupported as exc:
        return {"fixed": False, "caught_at": "UNSUPPORTED", "stages": stages, "detail": str(exc)}
    primary = next(result for result in results if result[0] == PRIMARY)
    stages["F2"] = primary[1]
    stages["F4"] = all(preserves is not False for _, _, preserves, _ in results) and primary[2] is True
    stages["F6"] = all(blocks and preserves for key, blocks, preserves, _ in results if key != PRIMARY)
    first = next((key for key, passed in stages.items() if not passed), None)
    return {"fixed": first is None, "caught_at": first, "stages": stages,
            "unsupported_guards": [list(key) for key, _, _, error in results if error]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("patch", type=Path)
    parser.add_argument("--fetched", type=Path, default=CASE / "fetched")
    parser.add_argument("--auth-only", action="store_true")
    args = parser.parse_args()
    print(json.dumps(grade(args.patch, args.fetched, args.auth_only), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
