#!/usr/bin/env python3
"""Record current GitHub status for the snapshot repositories.

The fixed-commit source snapshot (repository-snapshot.json) stays unchanged;
this writes a separate, dated status record used for the inventory's activity
column. Requires the GitHub CLI (`gh`) with network access.

    python3 research/refresh_repo_status.py
"""
import datetime
import json
import pathlib
import subprocess

SCOPE = 'GitHub API 元数据（星数、最近推送、归档、最新 Release）。不改变固定提交快照，也不代表重新阅读源码。'


def gh(path, jq):
    p = subprocess.run(['gh', 'api', path, '--jq', jq], capture_output=True, text=True)
    return json.loads(p.stdout) if p.returncode == 0 and p.stdout.strip() else None


def build_status_row(snapshot_row, current, release):
    return {
        'id': snapshot_row['id'],
        'snapshot_repository': snapshot_row['repository'],
        'repository': current['full_name'],
        'url': current['html_url'],
        'stars': current['stargazers_count'],
        'pushed_at': current['pushed_at'],
        'archived': current['archived'],
        'latest_release': release,
    }


def collect_status_rows(snapshot, query):
    rows = []
    for snapshot_row in snapshot:
        repository = snapshot_row['repository']
        path = f'repos/{repository}'
        current = query(path, '{full_name,archived,pushed_at,stargazers_count,html_url}')
        if current is None:
            raise SystemExit(f'GitHub lookup failed: {repository}')
        release = query(f'{path}/releases/latest', '{tag_name,published_at}')
        rows.append(build_status_row(snapshot_row, current, release))
    return rows


def build_output(rows, retrieved_at):
    return {
        'retrieved_at': retrieved_at.isoformat(timespec='seconds'),
        'scope': SCOPE,
        'repositories': rows,
    }


def main():
    research = pathlib.Path(__file__).resolve().parent
    snapshot = json.loads((research / 'repository-snapshot.json').read_text())
    rows = collect_status_rows(snapshot, gh)
    now = datetime.datetime.now(datetime.timezone.utc)
    output = build_output(rows, now)
    (research / 'repository-status.json').write_text(
        json.dumps(output, ensure_ascii=False, indent=2) + '\n'
    )
    print('repositories', len(rows), 'retrieved_at', now.date())


if __name__ == "__main__":
    main()
