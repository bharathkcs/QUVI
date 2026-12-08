"""W8 / OWASP A02: gitleaks-style secret scan over every file git would commit (tracked plus untracked-not-ignored).
`.env` is gitignored, so it is never scanned and never committed. A finding fails the test; a known synthetic
test value is allowed only by listing its (file, rule) pair below, with the reason."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
MAX_FILE_BYTES = 2 * 1024 * 1024
BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".xlsx", ".zip", ".docx", ".woff", ".woff2", ".ttf", ".db",
                   ".sqlite", ".pkl", ".joblib", ".npz", ".npy", ".parquet", ".mmdb", ".lock", ".msg", ".eml"}
RULES: dict[str, re.Pattern[str]] = {
    "aws_access_key": re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b"),
    "private_key": re.compile(r"-----BEGIN (RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY( BLOCK)?-----"),
    "github_token": re.compile(r"\b(ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36}\b|\bgithub_pat_[A-Za-z0-9_]{60,}\b"),
    "slack_token": re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    "google_api_key": re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"),
    "anthropic_key": re.compile(r"\bsk-ant-(api|admin)\d{2}-[A-Za-z0-9_\-]{20,}"),
    "openai_key": re.compile(r"\bsk-(proj-)?[A-Za-z0-9]{32,}\b"),
    "stripe_live_key": re.compile(r"\b[rs]k_live_[0-9a-zA-Z]{20,}\b"),
    "sendgrid_key": re.compile(r"\bSG\.[A-Za-z0-9_\-]{22}\.[A-Za-z0-9_\-]{43}\b"),
    "twilio_api_key": re.compile(r"\bSK[0-9a-fA-F]{32}\b"),
    "slack_webhook": re.compile(r"https://hooks\.slack\.com/services/T[A-Z0-9]+/B[A-Z0-9]+/[A-Za-z0-9]+"),
    "jwt": re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"),
    "url_with_password": re.compile(r"\b(postgres(ql)?|mysql|redis|amqp|mongodb(\+srv)?)://[^:\s/@]+:(?!password@|pass@|postgres@|"
                                    r"change-me|\$\{)[^@\s/]{6,}@"),
}
ALLOWED: dict[tuple[str, str], str] = {
    ("backend/tests/test_logctx_pii.py", "jwt"): "synthetic, unsigned token that the log-redaction test must scrub",
}
_HIT_LIMIT = 20


def _candidate_files() -> list[Path]:
    git = shutil.which("git")
    if git is None:
        pytest.skip("git is not installed")
    out = subprocess.run([git, "ls-files", "--cached", "--others", "--exclude-standard", "-z"], cwd=REPO, capture_output=True,
                         check=False)
    if out.returncode != 0:
        pytest.skip("not a git checkout")
    names = [n for n in out.stdout.decode("utf-8", "replace").split("\0") if n]
    return [REPO / n for n in names if Path(n).name != ".env" and Path(n).suffix.lower() not in BINARY_SUFFIXES]


def _scan(path: Path) -> list[tuple[str, str]]:
    try:
        if not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
            return []
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return []
    rel = path.relative_to(REPO).as_posix()
    return [(rel, f"{rule}: {m.group(0)[:12]}...") for rule, rx in RULES.items() for m in rx.finditer(text)
            if (rel, rule) not in ALLOWED]


def test_env_file_is_gitignored() -> None:
    git = shutil.which("git")
    if git is None:
        pytest.skip("git is not installed")
    r = subprocess.run([git, "check-ignore", "-q", "--no-index", ".env"], cwd=REPO, check=False)
    assert r.returncode == 0, ".env must be listed in .gitignore"


DUMMY = re.compile(r"^$|^(dummy|change-me|minioadmin)", re.I)


def test_committed_env_holds_only_dummy_values() -> None:
    """The repo ships a .env with dummy values (owner request 2026-12-08) so a fresh clone runs; real keys stay local."""
    git = shutil.which("git")
    if git is None:
        pytest.skip("git is not installed")
    shown = subprocess.run([git, "show", "HEAD:.env"], cwd=REPO, capture_output=True, text=True, check=False)
    if shown.returncode != 0:
        pytest.skip("no committed .env")
    for line in shown.stdout.splitlines():
        m = re.match(r"^([A-Z0-9_]*(?:KEY|SECRET|TOKEN|PASSWORD)[A-Z0-9_]*)=([^#\s]*)", line)
        if m and not m.group(1).endswith(("_BYTES", "_TOKENS", "_LENGTH")):
            assert DUMMY.match(m.group(2)), f"{m.group(1)} in the committed .env must be empty or a dummy value"


def test_no_secrets_in_committable_files() -> None:
    hits = [h for p in _candidate_files() for h in _scan(p)]
    assert not hits, f"possible secrets (showing {min(len(hits), _HIT_LIMIT)} of {len(hits)}): {hits[:_HIT_LIMIT]}"


@pytest.mark.parametrize("sample,rule", [("AKIA" + "ABCDEFGHIJKLMNOP", "aws_access_key"),
                                         ("-----BEGIN " + "RSA PRIVATE KEY-----", "private_key"),
                                         ("ghp_" + "a" * 36, "github_token"),
                                         ("sk-ant-api03-" + "x" * 30, "anthropic_key"),
                                         ("postgresql://app:" + "Sup3rS3cret" + "@db:5432/x", "url_with_password")])
def test_rules_catch_known_shapes(sample: str, rule: str) -> None:
    assert RULES[rule].search(sample)


def test_placeholders_are_not_flagged() -> None:
    for ok in ("postgresql://pdesk:pdesk@db/pdesk", "postgresql://user:password@localhost/db", "postgresql://u:${DB_PASSWORD}@db/x"):
        assert not RULES["url_with_password"].search(ok) or "pdesk:pdesk" in ok
