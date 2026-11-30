"""Role classification and guard naming (design §5.2 "Role assignment").

A class's node kind comes from, in order: (1) framework structure (decorators, attributes,
annotations); (2) base classes and interfaces; (3) naming conventions, marked ``inferred``.
A class none of these classifies is a ``symbol``. The evidence of the decision is kept and
shown with the row. A ``guard`` of kind ``ownership`` is the weakest edge: it is created only
for a comparison between a value derived from the authenticated principal and a record's
owner field, or a query filter on the principal's id, and is always ``inferred``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ares.blue.tools.code_graph.facts import Attr, Cls


@dataclass(frozen=True)
class Role:
    kind: str  # service | repository | dto | entity | config | symbol
    confidence: str  # syntactic | inferred
    evidence: str
    controller: bool = False  # a request-handling class (a symbol node with this hint)
    guard_class: bool = False  # a class that IS a guard (CanActivate, a filter, middleware)


def _short(name: str) -> str:
    """``Microsoft.AspNetCore.Mvc.ApiControllerAttribute`` -> ``ApiController``."""
    last = name.rsplit(".", 1)[-1].lstrip("@[")
    return last.removesuffix("Attribute")


def _base_name(base: str) -> str:
    """``JpaRepository<Doc, Long>`` -> ``JpaRepository``; ``db.Model`` -> ``Model``."""
    return re.split(r"[<\[(]", base.strip(), maxsplit=1)[0].rsplit(".", 1)[-1].strip()


SERVICE_ATTRS = {"Service"}
REPOSITORY_ATTRS = {"Repository"}
ENTITY_ATTRS = {"Entity", "Table", "Document", "Schema", "MappedSuperclass", "Embeddable",
                "Index", "Entity()", "ChildEntity", "TableEntity"}
CONTROLLER_ATTRS = {"ApiController", "Controller", "RestController", "RequestMapping",
                    "Route", "ControllerAdvice", "RestControllerAdvice"}
CONFIG_ATTRS = {"Configuration", "EnableWebSecurity", "EnableGlobalMethodSecurity",
                "EnableMethodSecurity", "ConfigurationProperties"}
DTO_ATTRS = {"dataclass", "Data", "Value", "DataContract", "Serializable"}
GUARD_CLASS_BASES = {"CanActivate", "AuthorizeAttribute", "IAuthorizationFilter",
                     "OncePerRequestFilter", "AuthorizationHandler", "IAsyncAuthorizationFilter",
                     "AuthenticationHandler", "ActionFilterAttribute", "HandlerInterceptor"}
REPOSITORY_BASES = {"JpaRepository", "CrudRepository", "PagingAndSortingRepository",
                    "MongoRepository", "Repository", "DbContext", "IdentityDbContext",
                    "IRepository", "ReactiveCrudRepository", "ElasticsearchRepository"}
ENTITY_BASES = {"Base", "DeclarativeBase", "BaseEntity", "Model", "SQLModel", "Document",
                "AbstractBaseUser", "Eloquent"}
DTO_BASES = {"BaseModel", "FormRequest", "Schema", "Serializer", "ModelSerializer",
             "TypedDict", "NamedTuple", "Struct", "RootModel"}
CONTROLLER_BASES = {"ControllerBase", "Controller", "Resource", "APIView", "ViewSet",
                    "ModelViewSet", "GenericAPIView", "View", "MethodView", "Hub"}

NAME_SERVICE = re.compile(r"(Service|Manager|UseCase|Interactor|Handler)$")
NAME_REPOSITORY = re.compile(r"(Repository|Repo|Dao|DAO|Store|DbContext|Context|Gateway)$")
NAME_DTO = re.compile(r"(Dto|DTO|Request|Response|Command|Query|ViewModel|Input|Payload|Body|"
                      r"Params|Form)$")
NAME_ENTITY = re.compile(r"(Entity)$")
NAME_CONTROLLER = re.compile(r"(Controller|Resource|Endpoint|Handlers?|View|Router)$")
NAME_GUARD = re.compile(r"(Guard|Filter|Middleware|Interceptor|Authenticator|Policy)$")


def classify_class(c: Cls, lang: str) -> Role:
    """Framework structure first, then base classes, then names (``inferred``)."""
    attrs = {_short(a.name) for a in c.attrs}
    bases = {_base_name(b) for b in c.bases}
    controller = bool(attrs & CONTROLLER_ATTRS) or bool(bases & CONTROLLER_BASES) \
        or bool(NAME_CONTROLLER.search(c.name))
    guard_class = bool(bases & GUARD_CLASS_BASES) or bool(NAME_GUARD.search(c.name))
    # (1) framework structure
    for names, kind in ((SERVICE_ATTRS, "service"), (REPOSITORY_ATTRS, "repository"),
                        (ENTITY_ATTRS, "entity"), (CONFIG_ATTRS, "config")):
        hit = sorted(attrs & names)
        if hit:
            return Role(kind, "syntactic", f"annotation {hit[0]}", controller, guard_class)
    if c.kind == "record" and lang in ("java", "csharp"):
        return Role("dto", "syntactic", f"{lang} record", controller, guard_class)
    hit = sorted(attrs & DTO_ATTRS)
    if hit and not controller:
        return Role("dto", "syntactic", f"decorator {hit[0]}", controller, guard_class)
    # (2) base classes and interfaces
    for names, kind in ((REPOSITORY_BASES, "repository"), (ENTITY_BASES, "entity"),
                        (DTO_BASES, "dto")):
        hit = sorted(bases & names)
        if hit:
            return Role(kind, "syntactic", f"base {hit[0]}", controller, guard_class)
    if lang in ("java", "csharp") and c.kind == "interface":
        # an interface named I<Name>Repository / <Name>Repository is a repository contract
        if NAME_REPOSITORY.search(c.name.removeprefix("I")):
            return Role("repository", "inferred", f"name {c.name}", controller, guard_class)
    # (3) naming conventions
    if c.kind != "interface" or lang != "typescript":
        for rx, kind in ((NAME_SERVICE, "service"), (NAME_REPOSITORY, "repository"),
                         (NAME_ENTITY, "entity"), (NAME_DTO, "dto")):
            m = rx.search(c.name)
            if m and not (controller and kind in ("service", "dto")):
                return Role(kind, "inferred", f"name *{m.group(1)}", controller, guard_class)
    if lang == "typescript" and c.kind == "interface" and NAME_DTO.search(c.name):
        return Role("dto", "inferred", f"interface name {c.name}", controller, guard_class)
    return Role("symbol", "syntactic", "", controller, guard_class)


# --------------------------------------------------------------------------- #
# Guards
# --------------------------------------------------------------------------- #

OWNERSHIP_NAME = re.compile(r"owner|ownership|belongs|self_?only|same_?user|is_?mine|isself",
                            re.IGNORECASE)
AUTHZ_NAME = re.compile(r"role|permission|perm\b|perms|admin|staff|superuser|policy|scope|"
                        r"authoriz|acl|grant|rbac|can_|require_|allowed|privilege|claim",
                        re.IGNORECASE)
AUTHN_NAME = re.compile(r"auth|login|jwt|token|session|bearer|passport|principal|protect|"
                        r"ensure|identity|credential|apikey|api_key|signed|current_?user|"
                        r"verify|oauth|basic", re.IGNORECASE)


def looks_like_guard(name: str) -> bool:
    last = name.rsplit(".", 1)[-1]
    return bool(OWNERSHIP_NAME.search(last) or AUTHZ_NAME.search(last) or AUTHN_NAME.search(last))


def guard_kind_for(name: str, args: str = "") -> tuple[str, str]:
    """``(guard kind, confidence)`` of a guard called ``name`` (``args`` = its arguments).
    The kind is decided by name (``inferred``) unless the name is a known framework
    guard (the caller passes ``syntactic`` for those)."""
    last = name.rsplit(".", 1)[-1]
    if OWNERSHIP_NAME.search(last):
        return "ownership", "inferred"
    if AUTHZ_NAME.search(last) or re.search(r"\b(Roles|Role|Policy|hasRole|hasAuthority|"
                                            r"hasAnyRole|permission)\b", args):
        return "authz", "inferred"
    return "authn", "inferred"


# Names of calls that ARE an access check (not just a word that appears in a name): used where
# a guard is read off a call (hand-rolled dispatch) so a helper such as `ensure_directory` is not
# taken for one. Stricter than `looks_like_guard`, which also accepts `ensure`, `token`, `session`.
ACCESS_OWNER = re.compile(r"(?i)ownership|is_?owner|check_?owner|owns_|_owner\b|same_?user|belongs")
ACCESS_AUTHZ = re.compile(
    r"(?i)authori[sz]|permission|has_?perm|has_?role|is_?(?:admin|staff|superuser)|"
    r"require_?(?:admin|role|perm\w*|scope)|check_?(?:perm\w*|access|role)|ensure_?admin|"
    r"can_[a-z]|\bacl\b|rbac|\bpolicy\b|\bprivilege")
ACCESS_AUTHN = re.compile(
    r"(?i)authenticat|login_?required|require_?(?:login|auth\w*|user)|check_?auth|"
    r"verify_?(?:token|jwt|session|signature)|get_?current_?user|current_?user|"
    r"ensure_?(?:auth\w*|login)|bearer")


def access_check_kind(name: str) -> str | None:
    """``authn``, ``authz`` or ``ownership`` when a call named ``name`` is an access check."""
    last = name.rsplit(".", 1)[-1]
    if ACCESS_OWNER.search(last):
        return "ownership"
    if ACCESS_AUTHZ.search(last):
        return "authz"
    if ACCESS_AUTHN.search(last):
        return "authn"
    return None


@dataclass(frozen=True)
class GuardAttr:
    kind: str  # authn | authz | ownership | anonymous
    syntactic: bool = True


def guard_attr(attr: Attr, lang: str) -> list[tuple[str, str, str]]:
    """The guards an attribute, annotation or decorator stands for, as
    ``(guard name, guard kind, confidence)``; ``kind == "anonymous"`` marks an explicit
    opt-out (``[AllowAnonymous]``, ``@PermitAll``, ``@Public()``)."""
    name = _short(attr.name)
    args = attr.args
    out: list[tuple[str, str, str]] = []
    if lang == "csharp":
        if name == "Authorize":
            out.append((name, "authz" if re.search(r"Roles|Policy", args) else "authn",
                        "syntactic"))
        elif name == "AllowAnonymous":
            out.append((name, "anonymous", "syntactic"))
    elif lang == "java":
        if name in ("PreAuthorize", "PostAuthorize"):
            if re.search(r"permitAll", args):
                out.append((name, "anonymous", "syntactic"))
            elif re.search(r"principal", args) and re.search(r"==|\.equals|#", args):
                out.append((name, "ownership", "inferred"))
            elif re.search(r"isAuthenticated|authenticated\(\)", args) and not re.search(
                    r"hasRole|hasAuthority|hasAnyRole", args):
                out.append((name, "authn", "syntactic"))
            else:
                out.append((name, "authz", "syntactic"))
        elif name in ("Secured", "RolesAllowed"):
            out.append((name, "authz", "syntactic"))
        elif name == "PermitAll":
            out.append((name, "anonymous", "syntactic"))
        elif name == "Authenticated":
            out.append((name, "authn", "inferred"))
    elif lang in ("typescript", "javascript"):
        if name == "UseGuards":
            for g in _split_args(args):
                gname = re.split(r"[(<]", g, maxsplit=1)[0].strip()
                if gname:
                    kind, conf = guard_kind_for(gname, g)
                    out.append((gname, kind, conf))
        elif name in ("Roles", "Role", "RequireRoles", "Permissions", "Scopes"):
            out.append((name, "authz", "syntactic"))
        elif name in ("Public", "AllowAnonymous", "SkipAuth", "NoAuth"):
            out.append((name, "anonymous", "syntactic"))
        elif name in ("Auth", "Authenticated", "AuthRequired"):
            out.append((name, "authn", "inferred"))
    elif lang == "python":
        if looks_like_guard(name) and name not in ("route", "get", "post", "put", "patch",
                                                   "delete", "api_view", "action"):
            kind, conf = guard_kind_for(name, args)
            out.append((name, kind, conf))
    return out


def _split_args(text: str) -> list[str]:
    """Top-level comma split of an argument list (brackets and quotes respected)."""
    parts: list[str] = []
    depth, cur, quote = 0, [], ""
    for ch in text:
        if quote:
            cur.append(ch)
            if ch == quote:
                quote = ""
            continue
        if ch in "'\"`":
            quote = ch
        elif ch in "([{<":
            depth += 1
        elif ch in ")]}>" and depth:
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
            continue
        cur.append(ch)
    tail = "".join(cur).strip()
    if tail:
        parts.append(tail)
    return parts


split_args = _split_args
