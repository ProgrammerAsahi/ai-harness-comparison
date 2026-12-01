#!/usr/bin/env python3
import datetime
import hashlib
import json
import re
import sys
import urllib.request
from pathlib import Path


KEYWORDS = re.compile(
    r"while |async .*run|async .*execute|async .*step|def .*loop|fn .*run|"
    r"fn .*execute|def .*memory|function.*compact|class .*Agent|snapshot|"
    r"checkpoint|sandbox|permission|context window|subagent|provider",
    re.IGNORECASE,
)


def select_line_indices(lines, is_document):
    """Return the zero-based indices for the excerpt in file order."""
    limit = 100 if is_document else 65
    indices = set(range(min(len(lines), limit)))
    for index in range(limit, len(lines)):
        if KEYWORDS.search(lines[index]):
            indices.update(range(max(limit, index - 1), min(len(lines), index + 3)))
            # Keep the last context group intact when it takes the total past 150.
            if len(indices) > 150:
                break
    return sorted(indices)


def format_excerpt(lines, indices):
    return "\n".join(f"{index + 1}: {lines[index]}" for index in indices)[:10500]


def build_review_record(repo, path, url, line_count, reviewed_at, data):
    return {
        "repo": repo,
        "path": path,
        "url": url,
        "lines": line_count,
        "review": "targeted excerpts and structure",
        "reviewed_at": reviewed_at,
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def replace_review_record(log, record):
    key = (record["repo"], record["path"])
    updated = [entry for entry in log if (entry["repo"], entry["path"]) != key]
    updated.append(record)
    return updated


def download_file(repo, sha, path, *, urlopen=None):
    if urlopen is None:
        urlopen = urllib.request.urlopen
    url = f"https://raw.githubusercontent.com/{repo}/{sha}/{path}"
    return urlopen(url, timeout=30).read()


def main(argv=None):
    root = Path(__file__).resolve().parent
    selection = json.loads((root / "review-selection.json").read_text())
    names = sys.argv[1:] if argv is None else argv
    log_path = root / "review-log.json"
    log = json.loads(log_path.read_text()) if log_path.exists() else []

    for repo, paths in selection.items():
        if names and repo not in names:
            continue
        repo_dir = root / "repos" / repo
        manifest = json.loads((repo_dir / "manifest.json").read_text())
        for path in paths:
            local_path = repo_dir / "files" / path
            source_repo = manifest["repo"]
            sha = manifest["sha"]
            url = f"https://github.com/{source_repo}/blob/{sha}/{path}"
            if not local_path.exists():
                try:
                    data = download_file(source_repo, sha, path)
                    local_path.parent.mkdir(parents=True, exist_ok=True)
                    local_path.write_bytes(data)
                except Exception as error:
                    print("MISSING", repo, path, str(error))
                    continue

            lines = local_path.read_text(errors="replace").splitlines()
            indices = select_line_indices(lines, is_document=local_path.suffix in (".md", ".mdx"))
            print(f"\n### {repo}/{path} ({len(lines)} lines)")
            print(format_excerpt(lines, indices))
            reviewed_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
            record = build_review_record(repo, path, url, len(lines), reviewed_at, local_path.read_bytes())
            log = replace_review_record(log, record)

    log_path.write_text(json.dumps(log, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
