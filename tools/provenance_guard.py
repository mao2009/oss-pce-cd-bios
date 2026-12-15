"""Provenance guard: scan changed content for prohibited artifacts (Issue #8).

A signature scanner is a tripwire, not a guarantee against infringement and not
a legal clearance. See docs/provenance.md. Rules, in order:
  1. sha256 in provenance/denylist.sha256 -> always fail (no allowlist bypass).
  2. Firmware/CD-image signatures in content -> always fail.
  3. Prohibited extensions, unallowlisted binaries, third-party paths, and
     third-party license markers in code files -> fail unless allowlisted.
Allowlist (provenance/allowlist.tsv: "<sha256>\\t<path>") is hash-pinned, so any
content change needs a new entry. Editing the allowlist, denylist or approver list
requires a verified maintainer approval (see pr_approval): the newest
provenance-approved label event must come from a login listed in the PR base's
provenance/approvers.txt, who is not the PR author and holds admin or maintain
role on the repository. Deleting or renaming away a gated file counts as a change
to it. While the base has no approver list (bootstrap), the list the PR adds is
used instead, limited to non-author admins. An empty list at the base is closed.
The label is never trusted on its own, and the approval only unlocks list edits;
it never overrides rules 1-2. Editing this guard itself is not gated here: human
review is the control for that.

A separate personal-development Owner path (owner_approval) is available for
Owner-managed original assets. It trusts the GitHub repository owner identity
and admin role, not a file in the PR, and requires an unedited PR comment that
fixes the PR number, HEAD, asset paths and SHA-256 values plus an independent
review attestation. It is limited to declared asset prefixes and never covers
changes to this guard, its tests, the CI workflow, the approver list or the
denylist.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check import git_output, resolve_commit  # noqa: E402  (shared Git helpers)

ROOT = Path(__file__).resolve().parents[1]
ALLOWLIST = "provenance/allowlist.tsv"
DENYLIST = "provenance/denylist.sha256"
APPROVERS = "provenance/approvers.txt"
GATED = {ALLOWLIST, DENYLIST, APPROVERS}
APPROVAL_LABEL = "provenance-approved"
APPROVER_ROLES = {"admin", "maintain"}
OWNER_APPROVAL_MARKER = "/provenance-owner-approve"
OWNER_ASSET_PREFIXES = ("assets/branding/",)
PERSONAL_APPROVAL_PROTECTED = {
    "tools/provenance_guard.py",
    "tests/host/test_provenance_guard.py",
    ".github/workflows/ci.yml",
    APPROVERS,
    DENYLIST,
    "docs/provenance.md",
}
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"

CHUNK_SIZE = 1 << 20  # bounded reads: large media is never loaded whole
OVERLAP = 64          # longer than every marker below, so chunk-spanning matches are still seen

PROHIBITED_EXTENSIONS = {".pce", ".hcd", ".bin", ".iso", ".img", ".cue", ".ccd", ".sub", ".toc",
                         ".chd", ".cdi", ".rom", ".wav", ".zip", ".7z", ".rar", ".tar", ".gz",
                         ".exe", ".dll", ".so", ".o", ".elf", ".a"}
THIRD_PARTY_DIRS = {"vendor", "third_party", "third-party", "external", "extern", "deps", "submodules"}
CODE_EXTENSIONS = {".s", ".asm", ".inc", ".c", ".h", ".cpp", ".cfg", ".py", ".sh", ".yml", ".yaml"}
# Signatures: ISO9660 volume descriptor (type 1, "CD001", version 1) and CD-ROM raw sector sync.
SIGNATURES = {
    "ISO9660 volume descriptor": re.compile(rb"\x01CD001\x01"),
    "CD-ROM raw sector sync": re.compile(rb"\x00\xff{10}\x00"),
}
# Marker text is split into adjacent literals so this file does not contain the text it scans for;
# tests/host/test_provenance_guard.py scans this file to keep that true.
LICENSE_MARKERS = re.compile(b"|".join(re.escape(text.encode()) for text in (
    "SPDX-" "License", "Copyright " "(c)", "GNU General " "Public License", "Permission is hereby " "granted")))


class ProvenanceViolation(Exception):
    pass


def load_allowlist(root):
    path = root / ALLOWLIST
    entries = set()
    if path.exists():
        for number, line in enumerate(path.read_text().splitlines(), 1):
            if not line.strip() or line.startswith("#"):
                continue
            digest, _, rel = line.partition("\t")
            if not re.fullmatch(r"[0-9a-f]{64}", digest) or not rel:
                raise ProvenanceViolation(f"{ALLOWLIST}:{number}: expected '<sha256>\\t<path>'")
            entries.add((digest, rel))
    return entries


def load_denylist(root):
    path = root / DENYLIST
    digests = set()
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip() and not line.startswith("#"):
                digests.add(line.split()[0].lower())
    return digests


def changed_entries(repo, base):
    """Return sorted (status, path) pairs: every tracked file as 'M' without a base, else changes from base.

    All statuses are kept (A, M, D, T, ...). Renames are not detected (--no-renames), so a rename
    appears as D of the old path plus A of the new one: a protected old path is gated like a deletion.
    """
    if base is None:
        return sorted(("M", p) for p in git_output(repo, "ls-files", "-z").split("\0") if p)
    output = subprocess.run(["git", "diff", "--name-status", "-z", "--no-renames", base, "--"],
                            cwd=repo, check=True, capture_output=True, text=True).stdout
    fields = [field for field in output.split("\0") if field]
    return sorted(zip(fields[0::2], fields[1::2]))


def resolve_base(repo, event_name="local", event=None, base=None):
    if event_name == "pull_request":
        sha = (event or {}).get("pull_request", {}).get("base", {}).get("sha")
        if not sha:
            raise ValueError("PR base SHA missing from event; cannot scope the provenance diff")
        return git_output(repo, "merge-base", resolve_commit(repo, sha), "HEAD")
    if event_name == "push":
        before = (event or {}).get("before")
        return None if not before or before == "0" * 40 else resolve_commit(repo, before)
    if base:
        return resolve_commit(repo, base)
    probe = subprocess.run(["git", "rev-parse", "--verify", "origin/main^{commit}"], cwd=repo,
                           capture_output=True, text=True)
    return git_output(repo, "merge-base", probe.stdout.strip(), "HEAD") if probe.returncode == 0 else None


def scan_stream(rel, stream, allowlist, denylist):
    """Return violation strings for one file, read in CHUNK_SIZE pieces without loading it whole."""
    digest = hashlib.sha256()
    head = b""          # first 8192 bytes, for the binary sniff
    tail = b""          # last OVERLAP bytes, so markers split across chunks are still matched
    found = set()
    licensed = False
    while chunk := stream.read(CHUNK_SIZE):
        digest.update(chunk)
        head = (head + chunk)[:8192]
        window = tail + chunk
        found.update(name for name, pattern in SIGNATURES.items() if pattern.search(window))
        licensed = licensed or LICENSE_MARKERS.search(window) is not None
        tail = window[-OVERLAP:]
    sha = digest.hexdigest()
    allowed = (sha, rel) in allowlist
    suffix = PurePosixPath(rel).suffix.lower()
    problems = []
    if sha in denylist:
        problems.append("sha256 is on the denylist")
    problems.extend(f"{name} signature" for name in SIGNATURES if name in found)
    if allowed:
        return problems
    if suffix in PROHIBITED_EXTENSIONS:
        problems.append(f"prohibited extension {suffix}")
    if b"\x00" in head:
        problems.append("unallowlisted binary content")
    parts = PurePosixPath(rel).parts
    if parts[0].lower() in THIRD_PARTY_DIRS or rel == ".gitmodules":
        problems.append("third-party path or submodule")
    if suffix in CODE_EXTENSIONS and licensed:
        problems.append("third-party license marker in code (needs audit + allowlist)")
    return problems


def approvers_at(repo, ref):
    """Logins listed in ref's approver file, or None when the file does not exist at ref."""
    result = subprocess.run(["git", "show", f"{ref}:{APPROVERS}"], cwd=repo, capture_output=True, text=True)
    if result.returncode != 0:
        return None
    return {line.strip() for line in result.stdout.splitlines() if line.strip() and not line.startswith("#")}


def trusted_approvers(repo, base, author, role_of):
    """Logins whose label may approve list edits. A PR cannot add itself to the trusted list.

    With a list at the PR base, that list alone counts (an empty list stays closed). Bootstrap, only
    while the base has no list: the list this PR adds, minus the author, limited to repository admins.
    """
    listed = approvers_at(repo, base)
    if listed is not None:
        return listed
    proposed = approvers_at(repo, "HEAD") or set()
    return {login for login in proposed if login != author and role_of(login) == "admin"}


def parse_github_time(value):
    """Parse a GitHub ISO-8601 timestamp; missing, naive or malformed values return None."""
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo is not None else None


def approval_from_events(events, pr_author, approvers, role_of, before=None):
    """True only if the latest provenance-approved label event is a trusted maintainer's labeling.

    events: issue timeline events (oldest first). role_of(login) -> repository role name.
    before: when set (main push), the approval must be strictly earlier than this merge time;
    every considered label event needs a valid timestamp, so missing or malformed times deny.
    """
    label_events = [e for e in events if e.get("event") in ("labeled", "unlabeled")
                    and (e.get("label") or {}).get("name") == APPROVAL_LABEL]
    if not label_events:
        return False
    if before is not None:
        deadline = parse_github_time(before)
        if deadline is None:
            return False
        stamped = []
        for order, event in enumerate(label_events):
            at = parse_github_time(event.get("created_at"))
            if at is None:
                return False
            stamped.append((at, order, event))
        latest_at, _, latest = max(stamped)
        if latest_at >= deadline:
            return False
        if sum(1 for at, _, _ in stamped if at == latest_at) != 1:
            return False  # same-second labeled/unlabeled events: order is not provable
    else:
        latest = sorted(label_events, key=lambda e: e.get("created_at", ""))[-1]
    actor = (latest.get("actor") or {}).get("login", "")
    if latest["event"] != "labeled" or not actor or actor == pr_author or actor not in approvers:
        return False
    return role_of(actor) in APPROVER_ROLES


def github_api(*arguments):
    return subprocess.run(["gh", "api", *arguments], check=True, capture_output=True, text=True).stdout


def role_of(slug, login):
    """Repository role for login from GitHub, or '' when unknown (fail closed)."""
    try:
        return github_api(f"repos/{slug}/collaborators/{login}/permission", "--jq", ".role_name").strip()
    except subprocess.CalledProcessError:
        return ""  # not a collaborator: no role, so no approval


def repository_owner(slug):
    """GitHub's owner login for the repository; this is the personal-path trust anchor."""
    return github_api(f"repos/{slug}", "--jq", ".owner.login").strip()


OWNER_APPROVAL_PATTERN = re.compile(
    r"\A\s*" + re.escape(OWNER_APPROVAL_MARKER) + r"\s*```json\s*(\{.*?\})\s*```\s*\Z", re.S)


def parse_owner_approval(body):
    """Return the JSON record only for one whole-comment approval command, or None.

    The comment must be exactly the marker followed by one fenced JSON object,
    apart from surrounding whitespace. Explanations, quotes, negation, marker
    suffixes, multiple markers or extra blocks are not approvals.
    """
    if not isinstance(body, str):
        return None
    match = OWNER_APPROVAL_PATTERN.fullmatch(body)
    if not match:
        return None
    try:
        record = json.loads(match.group(1))
    except json.JSONDecodeError:
        return None
    return record if isinstance(record, dict) else None


def allowlist_entries_at(repo, ref):
    """Allowlist entries at ref, or an empty set when the file is absent."""
    result = subprocess.run(["git", "show", f"{ref}:{ALLOWLIST}"], cwd=repo, capture_output=True, text=True)
    if result.returncode != 0:
        return set()
    entries = set()
    for number, line in enumerate(result.stdout.splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        digest, _, rel = line.partition("\t")
        if not re.fullmatch(r"[0-9a-f]{64}", digest) or not rel:
            raise ProvenanceViolation(f"{ALLOWLIST}@{ref}:{number}: expected '<sha256>\\t<path>'")
        entries.add((digest, rel))
    return entries


def review_evidence_valid(slug, number, evidence):
    """Check the evidence URL shape and target, not that the review exists or covered HEAD.

    The Owner and Supervisor must still verify the actual review evidence and the latest
    HEAD before merging. The guard does not claim to authenticate review quality.
    """
    if not isinstance(evidence, str):
        return False
    parsed = urlparse(evidence)
    if parsed.scheme != "https" or parsed.netloc != "github.com":
        return False
    parts = [part for part in parsed.path.split("/") if part]
    owner_repo = slug.split("/")
    if len(owner_repo) != 2 or parts[:4] != [owner_repo[0], owner_repo[1], "pull", str(number)]:
        return False
    for kind in ("issuecomment-", "pullrequestreview-", "discussion_r"):
        if parsed.fragment.startswith(kind) and parsed.fragment[len(kind):].isdigit():
            return True
    return False


def owner_approval_record_valid(repo, base, slug, record, number, head):
    """Validate one personal-development Owner approval record against this PR."""
    if not isinstance(record, dict):
        return False
    if record.get("pr") != number or record.get("head_sha") != head:
        return False
    review = record.get("review")
    if not isinstance(review, dict):
        return False
    if review.get("head_sha") != head or review.get("independent") is not True:
        return False
    if not review_evidence_valid(slug, number, review.get("evidence")):
        return False
    assets = record.get("assets")
    if not isinstance(assets, list) or not assets:
        return False
    denylist = load_denylist(repo)
    approved = {}
    for asset in assets:
        if not isinstance(asset, dict):
            return False
        path, digest = asset.get("path"), asset.get("sha256")
        if not isinstance(path, str) or not isinstance(digest, str):
            return False
        pure = PurePosixPath(path)
        if (not path.startswith(OWNER_ASSET_PREFIXES) or pure.is_absolute()
                or ".." in pure.parts or str(pure) != path):
            return False
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            return False
        if digest in denylist or path in approved:
            return False
        file = repo / path
        if not file.is_file() or file.is_symlink():
            return False
        computed = hashlib.sha256()
        with file.open("rb") as stream:
            for chunk in iter(lambda: stream.read(CHUNK_SIZE), b""):
                computed.update(chunk)
        if computed.hexdigest() != digest:
            return False
        approved[path] = digest
    entries = changed_entries(repo, base)
    touched = {rel for _, rel in entries}
    changed = {rel for status, rel in entries if status != "D"}
    if touched & PERSONAL_APPROVAL_PROTECTED:
        return False
    head_allowlist = load_allowlist(repo)
    changed_assets = {rel for rel in changed
                      if rel.startswith(OWNER_ASSET_PREFIXES) and any(path == rel for _, path in head_allowlist)}
    if changed_assets != set(approved):
        return False
    expected = {(digest, path) for path, digest in approved.items()}
    if not expected <= head_allowlist:
        return False  # the asset must stay pinned to the approved hash even without an allowlist edit
    gated = touched & GATED
    if gated - {ALLOWLIST}:
        return False
    if ALLOWLIST in touched:
        before = allowlist_entries_at(repo, base)
        if head_allowlist - before != expected or before - head_allowlist:
            return False
    return True


def owner_approval_for(repo, base, slug, number, head, merged_at=None):
    """Find a valid Owner approval comment for an exact PR and HEAD."""
    try:
        entries = changed_entries(repo, base)
        if not any(rel.startswith(OWNER_ASSET_PREFIXES) for _, rel in entries):
            return False
        owner = repository_owner(slug)
        if not owner:
            return False
        comments = [json.loads(line) for line in
                    github_api(f"repos/{slug}/issues/{number}/comments", "--paginate", "--jq", ".[]").splitlines()
                    if line]
    except (subprocess.CalledProcessError, json.JSONDecodeError, ValueError, OSError, KeyError, TypeError):
        return False
    for comment in comments:
        if (comment.get("user") or {}).get("login") != owner:
            continue
        if comment.get("author_association") != "OWNER":
            continue  # GitHub-side authority: the repository owner, not a PR-side claim
        created, updated = comment.get("created_at"), comment.get("updated_at")
        if not (isinstance(created, str) and created and created == updated):
            continue  # missing timestamps or an edited approval are not the reviewed record
        if merged_at is not None:
            created_at, merge_at = parse_github_time(created), parse_github_time(merged_at)
            if created_at is None or merge_at is None or created_at >= merge_at:
                continue  # approval must predate a provable merge time
        record = parse_owner_approval(comment.get("body") or "")
        if record is not None and owner_approval_record_valid(repo, base, slug, record, number, head):
            return True
    return False


def owner_approval(event_name, event, repo, base):
    """Personal-development Owner approval from an exact, auditable PR comment.

    The trust anchor is GitHub's repository owner identity and OWNER association, not a
    file in the PR. The unedited comment fixes the PR number, HEAD, asset paths and
    hashes, and the independent-review attestation. Missing or unavailable pieces deny.
    """
    if event_name != "pull_request":
        return False
    pr = (event or {}).get("pull_request", {})
    slug = os.environ.get("GITHUB_REPOSITORY", "")
    number = pr.get("number")
    head = (pr.get("head") or {}).get("sha", "")
    if not (slug and number and head):
        return False
    return owner_approval_for(repo, base, slug, number, head)


def push_approval(event_name, event, repo):
    """Reconstruct one merged PR for a main push and require its exact prior approval.

    The PR identity and HEAD come from GitHub's commit-to-PR API, never from the push
    payload or commit message. A push with multiple first-parent commits, multiple
    candidate PRs or a mismatched merge commit is ambiguous and denied.
    """
    if event_name != "push":
        return False
    slug = os.environ.get("GITHUB_REPOSITORY", "")
    before, after, ref = event.get("before", ""), event.get("after", ""), event.get("ref", "")
    if not (slug and ref == "refs/heads/main" and before and after
            and before != "0" * 40 and after != "0" * 40):
        return False
    try:
        if git_output(repo, "rev-parse", "HEAD") != after:
            return False
        if subprocess.run(["git", "merge-base", "--is-ancestor", before, after], cwd=repo).returncode != 0:
            return False
        commits = git_output(repo, "rev-list", "--first-parent", f"{before}..{after}").split()
        if len(commits) != 1 or commits[0] != after:
            return False
        prs = [json.loads(line) for line in
               github_api(f"repos/{slug}/commits/{after}/pulls", "--paginate", "--jq", ".[]").splitlines()
               if line]
    except (subprocess.CalledProcessError, json.JSONDecodeError, ValueError, OSError, KeyError, TypeError):
        return False
    candidates = [pr for pr in prs
                  if pr.get("state") == "closed" and pr.get("merged_at")
                  and (pr.get("base") or {}).get("ref") == "main"
                  and pr.get("merge_commit_sha") == after]
    if len(candidates) != 1:
        return False
    pr = candidates[0]
    number = pr.get("number")
    head = (pr.get("head") or {}).get("sha", "")
    merged_at = pr.get("merged_at")
    if not (number and head and merged_at) or parse_github_time(merged_at) is None:
        return False
    if owner_approval_for(repo, before, slug, number, head, merged_at):
        return True
    # Preserve an existing valid multi-admin label approval for the same merged PR.
    author = (pr.get("user") or {}).get("login", "")
    try:
        approvers = approvers_at(repo, before)
        if not author or not approvers:
            return False
        events = [json.loads(line) for line in
                  github_api(f"repos/{slug}/issues/{number}/events", "--paginate", "--jq", ".[]").splitlines()
                  if line]
    except (subprocess.CalledProcessError, json.JSONDecodeError, ValueError, OSError, KeyError, TypeError):
        return False
    return approval_from_events(events, author, approvers, lambda login: role_of(slug, login),
                                 before=merged_at)


def pr_approval(event_name, event, repo, base):
    """Query GitHub for a verified approval of the list edits. Any missing piece means no approval."""
    if event_name != "pull_request":
        return False
    pr = (event or {}).get("pull_request", {})
    slug = os.environ.get("GITHUB_REPOSITORY", "")
    number, author = pr.get("number"), (pr.get("user") or {}).get("login", "")
    if not (slug and number and author):
        return False
    role = lambda login: role_of(slug, login)
    approvers = trusted_approvers(repo, base, author, role)
    if approvers:
        events = [json.loads(line) for line in
                  github_api(f"repos/{slug}/issues/{number}/events", "--paginate", "--jq", ".[]").splitlines() if line]
        if approval_from_events(events, author, approvers, role):
            return True
    return owner_approval(event_name, event, repo, base)


def scan_repo(repo, base=None):
    """Return (paths, gated, problems) for changed content without deciding approval.

    The caller still owns the gated-list approval decision. This helper never treats an
    unapproved allowlist as trusted; it only reports what the content scan found.
    """
    allowlist = load_allowlist(repo)
    denylist = load_denylist(repo)
    entries = changed_entries(repo, base)
    paths = sorted({rel for _, rel in entries})
    gated = sorted(path for path in paths if path in GATED)
    problems = []
    for status, rel in entries:
        if status == "D":  # deleted: never opened; a protected path is already gated
            continue
        file = repo / rel
        if not file.is_file():
            continue
        with file.open("rb") as stream:
            problems.extend(f"{rel}: {problem}" for problem in scan_stream(rel, stream, allowlist, denylist))
    return paths, gated, problems


def check_repo(repo, base=None, approve=lambda: False):
    """Raise ProvenanceViolation listing every failing path; return the number of files scanned.

    approve() is consulted only when gated list files changed, so unrelated PRs never call the API.
    """
    paths, gated, problems = scan_repo(repo, base)
    failures = []
    if gated and not approve():
        failures.append(f"gated files changed without maintainer approval ({APPROVAL_LABEL} label from a trusted maintainer): {', '.join(gated)}")
    failures.extend(problems)
    if failures:
        raise ProvenanceViolation("\n".join(failures))
    return len(paths)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", help="comparison ref when not running under GitHub Actions")
    args = parser.parse_args(argv)
    event_name = os.environ.get("GITHUB_EVENT_NAME", "local")
    event_path = os.environ.get("GITHUB_EVENT_PATH")
    event = json.loads(Path(event_path).read_text()) if event_path else {}
    try:
        base = resolve_base(ROOT, event_name, event, args.base or os.environ.get("CHECK_BASE"))
        count = check_repo(ROOT, base, approve=lambda: pr_approval(event_name, event, ROOT, base) or push_approval(event_name, event, ROOT))
    except (ProvenanceViolation, ValueError, OSError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"provenance-guard FAIL: {error}") from error
    print(f"PASS provenance guard: {count} files scanned against {base or 'all tracked files'}")


if __name__ == "__main__":
    main()
