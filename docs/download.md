# Download and verify a release

Run these commands from the repository root with Python 3.10 or later. Downloading and verifying use only the Python standard library. The checked-out [manifest](../metadata/manifest.json) pins the release tag, paths, sizes and SHA-256 checksums. Use a trusted checkout of the tag that matches the desired data.

## Access

For a private release, authenticate GitHub CLI with an account that has access to the repository.

```sh
gh auth login --hostname github.com
python3 scripts/download_archive.py --month 2023-03
```

The downloader looks for `GH_TOKEN`, then `GITHUB_TOKEN`, then the active GitHub CLI credentials. If using a fine-grained token, grant read access to repository contents. Credentials go only to the GitHub API and are dropped on redirects to signed file URLs. Public releases also support `--anonymous` to skip the credential lookup. A private release may return a 404 when the account lacks access. Check the tag, account and token permissions if this happens. See [GitHub release asset downloads](https://docs.github.com/en/rest/releases/assets#get-a-release-asset).

## Choose a subset

By default, the downloader retrieves all monthly Parquet files under `data/parquet/`. Use `--dry-run` to see the selected paths and total bytes before making network requests. Set `--output` to the parent directory where the `parquet/` and `native/` folders belong.

```sh
python3 scripts/download_archive.py --dry-run
python3 scripts/download_archive.py --year 2023
python3 scripts/verify_archive.py --year 2023
```

For all Parquet files, omit the year or month.

```sh
python3 scripts/download_archive.py
python3 scripts/verify_archive.py
```

For the complete packed archive with its matching SQLite index and grid geometry, use `--format native`. Date filters apply to Parquet only. Keep the native files for each release together because index offsets refer to that specific snapshot.

```sh
python3 scripts/download_archive.py --format native --output data
python3 scripts/verify_archive.py --format native --output data
```

Use `--format both` for both representations. Use a separate destination for a different release or a local NOAA rebuild. Avoid pointing the downloader at a working archive with a running writer.

## Resume or repair

Rerun the same command after an interruption. The downloader skips files with matching size and SHA-256, resumes incomplete `.part` files when the server supports byte ranges, and restarts a transfer if the server returns the entire file. It retries transient errors up to three times after the first attempt. New files appear at their final paths once verified.

If a final file already exists and differs from the release, the downloader stops and leaves it intact. Move that file aside and rerun to fetch a clean copy. Run one downloader per destination at a time.

The offline verifier checks every selected manifest entry. It exits with status 0 on success or 1 for missing files or content mismatches. Extra files are ignored. This verifies the snapshot bytes. It does not establish completeness of the upstream NOAA archive or predictive skill.
