"""Read-only architecture metadata for the Orchestrator's source brief."""

from __future__ import annotations

import json
import os
import re
import stat
import tomllib
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from pydantic import BaseModel

_MAX_MANIFEST_BYTES = 512 * 1024
_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_VERSION = re.compile(r"[A-Za-z0-9<>=!~^*][A-Za-z0-9 ._+<>=!~^*,|-]{0,95}")
_PYTHON_TECH = {
    "django", "fastapi", "flask", "langgraph", "litellm", "pydantic", "pyjwt", "sqlalchemy",
}
_NODE_TECH = {"express", "fastify", "jsonwebtoken", "next", "react", "sequelize", "vue"}
_JAVA_TECH = {
    ("io.jsonwebtoken", "jjwt"): "JJWT",
    ("io.jsonwebtoken", "jjwt-api"): "JJWT",
    ("com.auth0", "java-jwt"): "Java JWT",
    ("org.hibernate.orm", "hibernate-core"): "Hibernate",
    ("org.postgresql", "postgresql"): "PostgreSQL JDBC",
    ("org.xerial", "sqlite-jdbc"): "SQLite JDBC",
    ("org.springframework.boot", "spring-boot-starter-security"): "Spring Security",
}


class Technology(BaseModel, frozen=True):
    name: str
    version: str | None = None


class SourceArchitecture(BaseModel, frozen=True):
    manifest: str
    project: str | None = None
    version: str | None = None
    technologies: tuple[Technology, ...] = ()


class ArchitectureBrief(BaseModel, frozen=True):
    manifests: tuple[SourceArchitecture, ...] = ()
    unreadable: tuple[str, ...] = ()

    def text(self) -> str:
        lines = []
        for manifest in self.manifests:
            project = manifest.project or "Unnamed project"
            if manifest.version:
                project += f" {manifest.version}"
            lines.append(f"{project} ({manifest.manifest})")
            lines.extend(
                f"- {tech.name} {tech.version or '(version unspecified in this manifest)'}"
                for tech in manifest.technologies
            )
        if self.unreadable:
            lines.append("Skipped manifests: " + ", ".join(self.unreadable) + ".")
        return "\n".join(lines) or "No supported project manifests were found in the source root."


def _matching(value: object, pattern: re.Pattern[str]) -> str | None:
    return value if isinstance(value, str) and pattern.fullmatch(value) else None


def _object(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _read_manifest(root: Path, name: str) -> str | None:
    try:
        descriptor = os.open(root / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(descriptor, "rb") as manifest:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValueError("Expected a regular manifest file")
        data = manifest.read(_MAX_MANIFEST_BYTES + 1)
    if len(data) > _MAX_MANIFEST_BYTES:
        raise ValueError("Manifest too large")
    return data.decode("utf-8-sig")


def _python_manifest(text: str) -> SourceArchitecture:
    project = _object(tomllib.loads(text).get("project"))
    runtime = _matching(project.get("requires-python"), _VERSION)
    technologies = [Technology(name="Python", version=runtime)]
    requirements = project.get("dependencies")
    for item in requirements if isinstance(requirements, list) else ():
        if not isinstance(item, str):
            continue
        match = re.match(r"([A-Za-z0-9_.-]+)(?:\[[^\]]*\])?\s*(.*)", item)
        if match and (name := match[1].lower()) in _PYTHON_TECH:
            version = match[2].split(";", 1)[0].strip()
            technologies.append(Technology(name=name, version=_matching(version, _VERSION)))
    return SourceArchitecture(
        manifest="pyproject.toml",
        project=_matching(project.get("name"), _LABEL),
        version=_matching(project.get("version"), _VERSION),
        technologies=tuple(technologies),
    )


def _node_manifest(text: str) -> SourceArchitecture:
    project = json.loads(text)
    if not isinstance(project, dict):
        raise ValueError("Expected a package manifest object")
    engines = _object(project.get("engines"))
    technologies = [Technology(name="Node.js", version=_matching(engines.get("node"), _VERSION))]
    declared = _object(project.get("dependencies"))
    technologies.extend(
        Technology(name=name, version=_matching(declared[name], _VERSION))
        for name in sorted(declared.keys() & _NODE_TECH)
    )
    return SourceArchitecture(
        manifest="package.json",
        project=_matching(project.get("name"), _LABEL),
        version=_matching(project.get("version"), _VERSION),
        technologies=tuple(technologies),
    )


def _maven_manifest(text: str) -> SourceArchitecture:
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise ValueError("Maven manifest contains a document type or entity declaration")
    project = ElementTree.fromstring(text)  # noqa: S314 - byte-bounded input without a DTD
    if project.tag.rsplit("}", 1)[-1] != "project":
        raise ValueError("Expected a Maven project document")

    def value(path: str) -> str | None:
        return project.findtext(path)

    def version(raw: str | None) -> str | None:
        if raw and raw.startswith("${") and raw.endswith("}"):
            prop = _matching(raw[2:-1], _LABEL)
            raw = value(f"{{*}}properties/{{*}}{prop}") if prop else None
        return _matching(raw, _VERSION)

    technologies = {"Java": version(value("{*}properties/{*}java.version"))}
    if (value("{*}parent/{*}groupId"), value("{*}parent/{*}artifactId")) == (
        "org.springframework.boot", "spring-boot-starter-parent",
    ):
        technologies["Spring Boot"] = version(value("{*}parent/{*}version"))

    dependencies = project.findall("{*}dependencies/{*}dependency")
    managed = project.findall("{*}dependencyManagement/{*}dependencies/{*}dependency")
    for dependency in [*managed, *dependencies]:
        artifact = dependency.findtext("{*}artifactId") or ""
        group = dependency.findtext("{*}groupId") or ""
        declared = version(dependency.findtext("{*}version"))
        if group == "org.springframework.boot":
            technologies["Spring Boot"] = technologies.get("Spring Boot") or declared
        if name := _JAVA_TECH.get((group, artifact)):
            technologies[name] = technologies.get(name) or declared
    return SourceArchitecture(
        manifest="pom.xml",
        project=_matching(value("{*}artifactId"), _LABEL),
        version=version(value("{*}version")),
        technologies=tuple(Technology(name=name, version=v) for name, v in technologies.items()),
    )


def inspect_architecture(root: Path) -> ArchitectureBrief:
    """Summarize declared dependencies from fixed files in an operator-selected root."""
    manifests = []
    unreadable = []
    for name, parse in (
        ("pyproject.toml", _python_manifest),
        ("pom.xml", _maven_manifest),
        ("package.json", _node_manifest),
    ):
        try:
            if (text := _read_manifest(root, name)) is not None:
                manifests.append(parse(text))
        except (OSError, ValueError, RecursionError, ElementTree.ParseError):
            unreadable.append(name)
    return ArchitectureBrief(manifests=tuple(manifests), unreadable=tuple(unreadable))
