"""Garfield-inspired directory policy: approved actions and nested group rules.

Threat model: authenticated support staff can call the API, but cannot alter
server-owned identity/group records or the deployed action registry.

Fixes: callers select a reviewed action ID, never publish executable source.
Replication decisions expand nested membership and give protected membership
precedence over every allow rule. This is still an explicit teaching policy,
not an implementation of Active Directory ACLs, Kerberos, or credential caching.
"""
from types import MappingProxyType
from core import App, Rejected


class Lab(App):
    def __init__(self, state):
        super().__init__(state)
        # Values are output of deployment-owned actions, not source to interpret.
        self.actions = MappingProxyType({"welcome": "WELCOME\n"})
        self.script_path = "welcome"
        # Group -> direct parent memberships. IDs are canonical, case-sensitive
        # fixture identifiers; aliases and AD distinguished names are not accepted.
        self.groups = MappingProxyType({
            "branch-staff": frozenset(),
            "domain-admins": frozenset(),
            "domain-controllers": frozenset(),
            "krbtgt": frozenset(),
            "nested-admins": frozenset({"domain-admins"}),
            "mixed-staff": frozenset({"branch-staff", "nested-admins"}),
            "branch-operators": frozenset({"branch-staff"}),
        })
        self.principals = MappingProxyType({
            "branch-user": frozenset({"branch-operators"}),
            "privileged-user": frozenset({"mixed-staff"}),
        })
        self.allow = {"branch-staff"}
        self.deny = frozenset({"domain-admins", "domain-controllers", "krbtgt"})

    def memberships(self, seeds):
        """Return transitive memberships; a visited set handles cycles safely.

        Unknown groups fail closed instead of becoming accidental new identities.
        Only server-provisioned graph data participates in authorization.
        """
        visited = set()
        pending = list(seeds)
        while pending:
            group = pending.pop()
            if group not in self.groups:
                raise Rejected(400, "unknown group")
            if group not in visited:
                visited.add(group)
                pending.extend(self.groups[group])
        return visited

    def eligible(self, memberships):
        """Protected membership overrides any direct or inherited allow rule."""
        return not bool(memberships & self.deny) and bool(memberships & self.allow)

    def handle(self, method, path, actor, data):
        """Authorize the actor before interpreting any policy-changing input."""
        self.user(actor)
        if method == "PUT" and path == "/directory/script":
            # Code publication is absent even for an admin: update the protected
            # deployment registry through code review, not a web request.
            raise Rejected(403, "action publishing is a deployment operation")
        if method == "PUT" and path == "/directory/reviewer":
            self.require(actor, "admin")
            name = self.text(data, "script", 40)
            if name not in self.actions:
                raise Rejected(400, "unapproved action")
            self.script_path = name
            return {"script": name}
        if method == "POST" and path == "/directory/login":
            self.require(actor, "reviewer")
            # Preserve the example's welcome behavior without writing or running
            # any script. This removes the original data-to-code boundary.
            return {"output": self.actions[self.script_path], "logical_identity": actor}
        if method == "PUT" and path == "/directory/replication":
            self.require(actor, "admin")
            group = self.text(data, "group", 40)
            if self.memberships({group}) & self.deny:
                raise Rejected(403, "protected principals cannot be cached")
            self.allow.add(group)
            return {"updated": True}
        if method == "POST" and path == "/directory/cache-decision":
            self.require(actor, "admin")
            # Callers may request a decision about an ID, but never supply its
            # memberships. Exactly one subject selector is accepted.
            if set(data) == {"group"}:
                memberships = self.memberships({self.text(data, "group", 40)})
            elif set(data) == {"principal"}:
                principal = self.text(data, "principal", 40)
                if principal not in self.principals:
                    raise Rejected(404, "unknown principal")
                memberships = self.memberships(self.principals[principal])
            else:
                raise Rejected(400, "choose one subject ID")
            return {"allowed": self.eligible(memberships)}
        raise Rejected(404, "not found")
