"""Exercise recipe packaging and publication using small, isolated Gradle projects."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import zipfile


REPOSITORY = Path(__file__).resolve().parents[1]


class PackagingRegression(unittest.TestCase):
    gradle = None
    work_root = None

    def setUp(self):
        self.project = Path(tempfile.mkdtemp(prefix=self._testMethodName + "-", dir=self.work_root))
        for name in ("build.gradle", "settings.gradle", "gradle.properties"):
            shutil.copyfile(REPOSITORY / name, self.project / name)
        self.recipe = self.project / "versions/test/linux/en-base"
        mappings = "tiny\t2\t0\tobf\tnamed\nc\ta/A\texample/Target\n\tm\t([Ljava/lang/String;)V\tmain\tmain\n"
        self.write("data/nested/mappings.tiny", mappings)
        self.write("fixes/Example.java.patch", "test patch\n")
        (self.recipe / "fixes/empty").mkdir()
        self.write("extra/settings.json", '{"enabled":true}\n')
        self.write("injections/example/Injected.java", "package example; class Injected {}\n")
        self.write("project-notes.txt", "Project input which is not recipe data.\n")
        self.write("draft-provenance.json", "{}\n")
        self.config = {
            "spec": 1,
            "version": "test",
            "java_target": 17,
            "data": {
                "mappings": "data/nested/mappings.tiny",
                "patches": "fixes/",
                "settings": "extra/settings.json",
                "injected": "injections",
            },
            "steps": {"main": []},
            "functions": {},
            "libraries": {"main": []},
            "results": {"main": {key: "unused" for key in ("sources", "gameJar", "gameJarWithSources")}},
        }
        self.save_config()
        self.write("recipe.properties",
                   "gameVersion=test\nplatform=linux\nlanguage=en\nvariant=base\nrevision=1\nruntimeTools=\n")
        self.write("mappings-provenance.json", json.dumps({
            "sha256": hashlib.sha256(mappings.encode()).hexdigest(),
        }))
        self.invocations = 0

    def write(self, relative, text):
        target = self.recipe / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))

    def save_config(self):
        self.write("config.json", json.dumps(self.config, indent=2) + "\n")

    def exclude_declared_file(self):
        with (self.project / "build.gradle").open("a", encoding="utf-8") as build:
            build.write("\nsubprojects { tasks.named('packageRecipe') { exclude 'extra/settings.json' } }\n")

    def run_gradle(self, *arguments, succeeds=True):
        self.invocations += 1
        result = subprocess.run(
            [str(self.gradle), "-p", str(self.project), *arguments,
             "--offline", "--console=plain", "--max-workers=1", "--configuration-cache", "--stacktrace"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
        )
        log = self.project / f"gradle-{self.invocations}.log"
        log.write_text(result.stdout, encoding="utf-8")
        self.assertEqual(result.returncode == 0, succeeds, f"Unexpected build result; see {log}\n{result.stdout[-5000:]}")
        return result.stdout

    def test_declared_data_is_complete_and_packaging_is_reproducible(self):
        self.run_gradle("packageRecipe")
        package = next((self.project / "build").rglob("starsector-nanoform-*.zip"))
        original = package.read_bytes()
        with zipfile.ZipFile(package) as archive:
            self.assertIsNone(archive.testzip())
            for name in (
                "config.json", "recipe.properties", "mappings-provenance.json",
                "data/nested/mappings.tiny", "fixes/Example.java.patch", "fixes/empty/",
                "extra/settings.json", "injections/example/Injected.java",
            ):
                self.assertIn(name, archive.namelist())
                if not name.endswith("/"):
                    self.assertEqual(archive.read(name), (self.recipe / name).read_bytes())
            self.assertNotIn("project-notes.txt", archive.namelist())
            self.assertNotIn("draft-provenance.json", archive.namelist())
            self.assertNotIn("build.gradle", archive.namelist())
        self.assertIn("Reusing configuration cache.", self.run_gradle("packageRecipe"))
        self.run_gradle("packageRecipe", "--rerun-tasks")
        self.assertEqual(original, package.read_bytes())

    def test_final_archive_check_rejects_an_excluded_data_file(self):
        self.exclude_declared_file()
        output = self.run_gradle("packageRecipe", succeeds=False)
        self.assertIn("Missing packaged recipe data settings: extra/settings.json", output)

    def test_sourcefix_override_only_rewrites_a_different_coordinate(self):
        original = "io.github.nanoforged:vineflower-sourcefix:1.0"
        replacement = "io.github.nanoforged:vineflower-sourcefix:1.1"
        self.config["functions"]["decompile"] = {"classpath": [original]}
        self.save_config()
        self.run_gradle("packageRecipe")
        package = next((self.project / "build").rglob("starsector-nanoform-*.zip"))
        expected = package.read_bytes()
        self.run_gradle("packageRecipe", "-PsourcefixArtifact=" + original)
        self.assertEqual(expected, package.read_bytes())

        repository = self.project / "publication"
        self.run_gradle("publish", "-PsourcefixArtifact=" + replacement,
                        "-PnanoFormPublishUrl=" + repository.as_uri())
        with zipfile.ZipFile(next(repository.rglob("*.zip"))) as archive:
            packaged = json.loads(archive.read("config.json"))
            self.assertEqual([replacement], packaged["functions"]["decompile"]["classpath"])
        module = json.loads(next(repository.rglob("*.module")).read_text("utf-8"))
        tools = next(variant for variant in module["variants"] if variant["name"] == "recipeTools")
        self.assertEqual(["1.1"], [dep["version"]["requires"] for dep in tools["dependencies"]])

    def test_both_publication_paths_require_the_archive_check(self):
        self.exclude_declared_file()
        repository = self.project / "publication"
        for arguments in (
            ("publish", "-PnanoFormPublishUrl=" + repository.as_uri()),
            ("publishToMavenLocal", "-Dmaven.repo.local=" + str(repository)),
        ):
            output = self.run_gradle(*arguments, succeeds=False)
            self.assertIn("Missing packaged recipe data settings: extra/settings.json", output)
            self.assertEqual([], list(repository.rglob("*.zip")))

    def test_unsafe_data_fails_before_packaging_or_publication(self):
        self.config["data"]["outside"] = "../outside.txt"
        self.write("../outside.txt", "outside recipe root\n")
        self.save_config()
        repository = self.project / "publication"
        output = self.run_gradle("publish", "-PnanoFormPublishUrl=" + repository.as_uri(), succeeds=False)
        self.assertIn("Missing or unsafe recipe data outside: ../outside.txt", output)
        self.assertEqual([], list(repository.rglob("*.zip")))

    def test_valid_publication_contains_the_verified_recipe(self):
        repository = self.project / "publication"
        self.run_gradle("publish", "-PnanoFormPublishUrl=" + repository.as_uri())
        report = next((self.project / "build").rglob("packaged-recipe.json"))
        self.assertIn("data/nested/mappings.tiny", json.loads(report.read_text())["dataEntries"])
        packages = list(repository.rglob("*.zip"))
        self.assertEqual(1, len(packages))
        with zipfile.ZipFile(packages[0]) as archive:
            self.assertIn("extra/settings.json", archive.namelist())

    def test_default_build_requires_only_the_checked_in_snapshot(self):
        snapshot = (self.recipe / "data/nested/mappings.tiny").read_bytes()
        self.write("mappings-provenance.json", json.dumps({
            "artifact": "example.private:paragon:test+build.1:obf-named-intermediary-fallback",
            "intermediaryArtifact": "example.private:intermediary:test+build.1",
            "sha256": hashlib.sha256(snapshot).hexdigest(),
        }))
        self.run_gradle("build", "-Dmaven.repo.local=" + str(self.project / "empty-repository"))
        package = next((self.project / "build").rglob("starsector-nanoform-*.zip"))
        with zipfile.ZipFile(package) as archive:
            self.assertEqual(snapshot, archive.read("data/nested/mappings.tiny"))
        report = next((self.project / "build").rglob("reports/recipe.json"))
        self.assertIsNone(json.loads(report.read_text())["verifiedIntermediary"])

    def test_rejects_internal_metadata_in_the_public_snapshot(self):
        mapped = (self.recipe / "data/nested/mappings.tiny").read_text(encoding="utf-8")
        unsafe = mapped.replace("\nc\t", "\n\tsourcesector-next-class\t123\nc\t")
        self.write("data/nested/mappings.tiny", unsafe)
        self.write("mappings-provenance.json", json.dumps({
            "sha256": hashlib.sha256(unsafe.encode()).hexdigest()
        }))
        result = self.run_gradle("packageRecipe", succeeds=False)
        self.assertIn("SourceSector metadata", result)

    def test_requested_upstream_verification_requires_coordinates(self):
        options = ("build", "-PmappingRepository=" + (self.project / "mapping-repo").as_uri())
        result = self.run_gradle(*options, succeeds=False)
        self.assertIn("Missing Paragon coordinate", result)
        self.write("mappings-provenance.json", json.dumps({
            "artifact": "io.github.nanoforged:paragon:test+build.1",
            "readableSha256": "0" * 64,
        }))
        result = self.run_gradle(*options, succeeds=False)
        self.assertIn("Missing Intermediary coordinate", result)

    def mapping_jar(self, name, classifier=""):
        repository = self.project / "mapping-repo"
        version = repository / "io/github/nanoforged" / name / "test+build.1"
        version.mkdir(parents=True)
        (version / f"{name}-test+build.1.pom").write_text(
            "<project><modelVersion>4.0.0</modelVersion><groupId>io.github.nanoforged</groupId>"
            f"<artifactId>{name}</artifactId><version>test+build.1</version></project>", encoding="utf-8")
        return version / f"{name}-test+build.1{classifier}.jar"

    def test_pinned_mapping_artifact_must_match_the_recipe_before_publication(self):
        coordinate = "io.github.nanoforged:paragon:test+build.1:obf-named-intermediary-fallback"
        mappings = (self.recipe / "data/nested/mappings.tiny").read_bytes()
        self.write("mappings-provenance.json", json.dumps({
            "artifact": coordinate,
            "sha256": hashlib.sha256(mappings).hexdigest(),
        }))
        repository = self.project / "mapping-repo"
        jar = self.mapping_jar("paragon", "-obf-named-intermediary-fallback")
        publication = self.project / "publication"
        args = ("publish", "-PmappingRepository=" + repository.as_uri(),
                "-PnanoFormPublishUrl=" + publication.as_uri())
        with zipfile.ZipFile(jar, "w") as archive:
            archive.writestr("mappings/mappings.tiny", mappings.replace(b"example/Target", b"example/Wrong"))
        result = self.run_gradle(*args, succeeds=False)
        self.assertIn("Paragon SHA-256 mismatch for mappings.tiny", result)
        self.assertEqual([], list(publication.rglob("*.zip")))

        with zipfile.ZipFile(jar, "w") as archive:
            archive.writestr("mappings/mappings.tiny", mappings)
        self.run_gradle(*args)
        with zipfile.ZipFile(next(publication.rglob("*.zip"))) as archive:
            self.assertEqual(mappings, archive.read("data/nested/mappings.tiny"))
            self.assertNotIn("mappings/mappings.tiny", archive.namelist())

    def test_intermediary_and_readable_must_match_the_pinned_baseline(self):
        mappings = (self.recipe / "data/nested/mappings.tiny").read_bytes()
        upstream = mappings.replace(b"\nc\t", b"\n\tsourcesector-next-class\t1\nc\t")
        table = b"tiny\t2\t0\tobf\tintermediary\nc\ta/A\tgame/class_0\n"
        readable = b"tiny\t2\t0\tintermediary\tnamed\nc\tgame/class_0\texample/Target\n"
        provenance = {
            "artifact": "io.github.nanoforged:paragon:test+build.1:obf-named-intermediary-fallback",
            "intermediaryArtifact": "io.github.nanoforged:intermediary:test+build.1",
            "exportSha256": hashlib.sha256(upstream).hexdigest(),
            "stableTableSha256": hashlib.sha256(table).hexdigest(),
            "readableSha256": hashlib.sha256(readable).hexdigest(),
            "sha256": hashlib.sha256(mappings).hexdigest(),
        }
        self.write("mappings-provenance.json", json.dumps(provenance))
        with zipfile.ZipFile(self.mapping_jar("paragon", "-obf-named-intermediary-fallback"), "w") as archive:
            archive.writestr("mappings/mappings.tiny", upstream)
        baseline = self.mapping_jar("intermediary")
        target = self.project / "publication"
        args = ("publish", "-PmappingRepository=" + (self.project / "mapping-repo").as_uri(),
                "-PnanoFormPublishUrl=" + target.as_uri())
        for changed in ["mappings.tiny", "mappings.tiny.readable", None]:
            with zipfile.ZipFile(baseline, "w") as archive:
                for name, data in [("mappings.tiny", table), ("mappings.tiny.readable", readable)]:
                    archive.writestr("mappings/" + name, data + b"changed" if name == changed else data)
            output = self.run_gradle(*args, succeeds=changed is None)
            if changed:
                self.assertIn("Intermediary SHA-256 mismatch for " + changed, output)
                self.assertEqual([], list(target.rglob("*.zip")))
        with zipfile.ZipFile(next(target.rglob("*.zip"))) as archive:
            self.assertNotIn("mappings/mappings.tiny.readable", archive.namelist())
            self.assertEqual(mappings, archive.read("data/nested/mappings.tiny"))
        verified = next(target.rglob("*.zip")).read_bytes()
        self.run_gradle("build")
        standalone = next((self.project / "build").rglob("starsector-nanoform-*.zip"))
        self.assertEqual(verified, standalone.read_bytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gradle", type=Path, default=os.environ.get("GRADLE_EXECUTABLE")
                        or REPOSITORY / ("gradlew.bat" if os.name == "nt" else "gradlew"))
    parser.add_argument("--work-dir", type=Path, default=REPOSITORY / "build/packaging-regression")
    options = parser.parse_args()
    PackagingRegression.gradle = options.gradle.resolve()
    PackagingRegression.work_root = options.work_dir.resolve()
    PackagingRegression.work_root.mkdir(parents=True, exist_ok=True)
    print(f"Regression projects and logs: {PackagingRegression.work_root}", flush=True)
    unittest.main(argv=[__file__], verbosity=2)
