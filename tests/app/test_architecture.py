from pathlib import Path

from ares.app.architecture import Technology, inspect_architecture


def test_maven_brief_reads_declared_versions_and_omits_source(tmp_path: Path) -> None:
    (tmp_path / "pom.xml").write_text(
        """<project xmlns="http://maven.apache.org/POM/4.0.0">
        <artifactId>sample-app</artifactId><version>1.0.0</version>
        <parent><groupId>org.springframework.boot</groupId>
        <artifactId>spring-boot-starter-parent</artifactId><version>3.3.1</version></parent>
        <properties><java.version>21</java.version><jwt.version>0.12.6</jwt.version></properties>
        <dependencies><dependency><groupId>io.jsonwebtoken</groupId><artifactId>jjwt-api</artifactId>
        <version>${jwt.version}</version></dependency></dependencies>
        </project>""",
        encoding="utf-8",
    )
    (tmp_path / "App.java").write_text("private source body", encoding="utf-8")

    brief = inspect_architecture(tmp_path)
    assert brief.manifests[0].project == "sample-app"
    assert brief.manifests[0].technologies == (
        Technology(name="Java", version="21"),
        Technology(name="Spring Boot", version="3.3.1"),
        Technology(name="JJWT", version="0.12.6"),
    )
    assert "private source body" not in brief.text()
    assert "<artifactId>" not in brief.text()


def test_python_and_node_briefs_report_declarations_without_dependency_urls(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "service"\nrequires-python = ">=3.12"\n'
        'dependencies = ["fastapi>=0.110", "pyjwt @ https://example.invalid/private.whl"]\n',
        encoding="utf-8",
    )
    (tmp_path / "package.json").write_text(
        '{"name":"console", "dependencies":{"express":"^4.21.0", "react":"^19.0.0"}}',
        encoding="utf-8",
    )
    text = inspect_architecture(tmp_path).text()
    assert "Python >=3.12" in text
    assert "fastapi >=0.110" in text
    assert "pyjwt (version unspecified in this manifest)" in text
    assert "express ^4.21.0" in text
    assert "example.invalid" not in text


def test_brief_skips_symlinks_dtds_and_oversized_manifests(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    outside = tmp_path / "outside.toml"
    outside.write_text('[project]\nname = "private-project"', encoding="utf-8")
    (root / "pyproject.toml").symlink_to(outside)
    (root / "pom.xml").write_text("<!DOCTYPE project><project/>", encoding="utf-8")
    (root / "package.json").write_text(" " * (512 * 1024 + 1), encoding="utf-8")
    brief = inspect_architecture(root)
    assert brief.manifests == ()
    assert brief.unreadable == ("pyproject.toml", "pom.xml", "package.json")
    assert "private-project" not in brief.text()
