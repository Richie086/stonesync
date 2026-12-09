"""Guards for the hardened container image (issue #40)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = (ROOT / "Dockerfile").read_text()
IGNORE = (ROOT / ".dockerignore").read_text().split()


def test_base_image_pinned_by_digest():
    assert re.search(r"^FROM \S+@sha256:[0-9a-f]{64}$", DOCKERFILE, re.M)


def test_runs_as_non_root_numeric_user():
    users = re.findall(r"^USER (\S+)$", DOCKERFILE, re.M)
    assert users and users[-1].split(":")[0].isdigit() and users[-1].split(":")[0] != "0"


def test_has_healthcheck_and_no_blanket_copy():
    assert "HEALTHCHECK" in DOCKERFILE
    assert not re.search(r"^COPY \. ", DOCKERFILE, re.M)


def test_dev_only_dependencies_are_not_installed():
    assert "grep -vi '^pytest'" in DOCKERFILE


def test_dockerignore_keeps_junk_and_secrets_out_of_the_image():
    for pattern in ("node_modules", ".git", ".venv", "tests", ".env*", "*.pem", "*.key", "playwright-report"):
        assert pattern in IGNORE, pattern
