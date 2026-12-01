#!/usr/bin/env python3
"""Restore only pinned, hashed citation files; never execute downloaded code."""
import argparse
import hashlib
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from urllib import request
from urllib.parse import quote


def validate_keys(parser, keys, records):
    known = {key for key, _ in records}
    unknown = set(keys) - known
    if unknown:
        parser.error('Unknown repository keys: ' + ', '.join(sorted(unknown)))


def validate_path(path):
    relative = PurePosixPath(path)
    if relative.is_absolute() or '..' in relative.parts:
        raise ValueError('Unsafe source path')


def download_url(record, path):
    return (
        f"https://raw.githubusercontent.com/{record['repository']}/{record['commit']}/"
        f"{quote(path, safe='/')}"
    )


def download_source(record, path, *, opener=None):
    if opener is None:
        opener = request.urlopen
    source_request = request.Request(
        download_url(record, path),
        headers={'User-Agent': 'ai-harness-comparison-source-restore'},
    )
    expected_size = record['bytes']
    with opener(source_request, timeout=60) as response:
        data = response.read(expected_size + 1)
    if len(data) != expected_size or hashlib.sha256(data).hexdigest() != record['sha256']:
        raise ValueError('Downloaded source does not match saved evidence: ' + record['url'])
    return data


def write_atomically(target, data):
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as directory:
        temporary = Path(directory) / 'source.tmp'
        temporary.write_bytes(data)
        temporary.replace(target)


def main(argv=None):
    # Loading these records reads the manifest, so defer it until the command runs.
    from source_records import RESEARCH, SOURCE_RECORDS, verify_source

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('keys', nargs='*', help='Optional repository keys; omit to restore all registered citations.')
    args = parser.parse_args(argv)
    validate_keys(parser, args.keys, SOURCE_RECORDS)

    restored = 0
    for (key, path), record in SOURCE_RECORDS.items():
        if args.keys and key not in args.keys:
            continue
        validate_path(path)
        if verify_source(key, path):
            continue
        data = download_source(record, path)
        write_atomically(RESEARCH / 'repos' / key / 'files' / path, data)
        restored += 1
    print(f'Restored {restored} pinned source files; no downloaded code executed.')


if __name__ == "__main__":
    main()
