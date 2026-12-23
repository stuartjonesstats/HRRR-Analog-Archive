"""Resume GitHub release assets and check size and SHA-256 before publication."""

import http.client
import json
import os
import re
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

if __package__:
    from .verify_archive import BLOCK, MANIFEST, cli, destination, matches, select
else:
    from verify_archive import BLOCK, MANIFEST, cli, destination, matches, select


class SecureRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).scheme != "https":
            raise ValueError("Refusing a non-HTTPS redirect.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def github_token():
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        return token
    try:
        result = subprocess.run(
            ["gh", "auth", "token", "--hostname", "github.com"],
            capture_output=True,
            check=True,
            timeout=10,
            text=True,
        )
        return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


class Release:
    def __init__(self, manifest, token):
        repo = manifest["repository"]
        if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", repo):
            raise ValueError("Invalid GitHub repository.")
        self.tag = quote(manifest["tag"], safe="")
        self.api = f"https://api.github.com/repos/{repo}/releases"
        self.public = f"https://github.com/{repo}/releases/download/{self.tag}"
        self.token = token
        self.opener = build_opener(SecureRedirect())
        self.ids = None

    def _open(self, url, offset=0, metadata=False):
        req = Request(
            url,
            headers={
                "User-Agent": "HRRR-Analog-Archive",
                "Accept": "application/vnd.github+json"
                if metadata
                else "application/octet-stream",
            },
        )
        if offset:
            req.add_header("Range", f"bytes={offset}-")
        if self.token and urlsplit(url).netloc == "api.github.com":
            # urllib omits unredirected headers when following the signed asset URL.
            req.add_unredirected_header("Authorization", "Bearer " + self.token)
        return self.opener.open(req, timeout=90)

    def _asset_ids(self):
        with self._open(f"{self.api}/tags/{self.tag}", metadata=True) as response:
            release_id = int(json.load(response)["id"])
        ids = {}
        page = 1
        while True:
            url = f"{self.api}/{release_id}/assets?per_page=100&page={page}"
            with self._open(url, metadata=True) as response:
                rows = json.load(response)
            ids.update(
                (r["name"], int(r["id"])) for r in rows if r["state"] == "uploaded"
            )
            if len(rows) < 100:
                return ids
            page += 1

    def open_asset(self, name, offset):
        if not self.token:
            return self._open(f"{self.public}/{quote(name, safe='')}", offset)
        if self.ids is None:
            self.ids = self._asset_ids()
        if name not in self.ids:
            raise ValueError(f"Missing asset {name} in published release.")
        return self._open(f"{self.api}/assets/{self.ids[name]}", offset)


def transfer(release, asset, part):
    size = asset["bytes"]
    offset = part.stat().st_size if part.exists() else 0
    if offset > size:
        raise ValueError(f"Oversized partial file. Move {part} aside before retrying.")
    if offset < size:
        with release.open_asset(asset["name"], offset) as response:
            if response.status == 206:
                expected = f"bytes {offset}-{size - 1}/{size}"
                if response.headers.get("Content-Range") != expected:
                    raise ValueError("Unexpected HTTP range. Partial file preserved.")
            elif response.status == 200:
                offset = 0  # Range ignored. Start over rather than appending a full response.
            else:
                raise ValueError(f"Unexpected HTTP status {response.status}.")
            with part.open("ab" if offset else "wb") as output:
                while block := response.read(BLOCK):
                    if output.tell() + len(block) > size:
                        raise ValueError(
                            "Response exceeds the size recorded in the manifest."
                        )
                    output.write(block)
        if part.stat().st_size < size:
            raise ConnectionError("Incomplete response.")
    if not matches(part, asset):
        part.unlink()  # The bad partial cannot be resumed.
        raise ConnectionError("SHA-256 mismatch. Retrying from scratch.")


def download(release, asset, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    if part.is_symlink():
        raise ValueError(f"Refusing a symlink at {part}.")
    for attempt in range(4):
        try:
            transfer(release, asset, part)
            part.replace(path)
            return
        except HTTPError as exc:
            exc.close()
            if exc.code in (401, 403, 404):
                raise ValueError(
                    f"HTTP {exc.code}. Check the release tag, GitHub access and API limits."
                ) from None
            if exc.code not in (408, 429, 500, 502, 503, 504):
                raise ValueError(
                    f"HTTP {exc.code} downloading {asset['name']}."
                ) from None
            reason = f"HTTP {exc.code}"
        except (
            URLError,
            ConnectionError,
            TimeoutError,
            http.client.HTTPException,
        ) as exc:
            reason = type(exc).__name__
        if attempt == 3:
            raise ValueError(
                f"{asset['name']} failed after four attempts ({reason}). Rerun to resume."
            )
        print(f"Retrying {asset['name']} ({reason}).", file=sys.stderr)
        time.sleep(2**attempt)


def main():
    parser = cli("Download verified HRRR release files.")
    parser.add_argument(
        "--anonymous",
        action="store_true",
        help="Use public GitHub URLs without credentials.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show selected files without network or disk writes.",
    )
    args = parser.parse_args()
    try:
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
        assets = select(args, manifest)
        size = sum(a["bytes"] for a in assets)
        print(f"{manifest['tag']} · {len(assets)} files · {size:,} bytes")
        release = None
        for i, asset in enumerate(assets, 1):
            path = destination(args.output, asset)
            if args.dry_run:
                print(f"{asset['bytes']:>12,}  {path}")
                continue
            if matches(path, asset):
                continue
            if path.exists():
                raise ValueError(
                    f"Existing file differs from the release. Move {path} aside or choose another --output."
                )
            if release is None:
                release = Release(manifest, "" if args.anonymous else github_token())
            print(f"[{i}/{len(assets)}] {asset['name']}", flush=True)
            download(release, asset, path)
        if not args.dry_run:
            print(f"Verified {len(assets)} files in {args.output}.")
        return 0
    except KeyboardInterrupt:
        print("Interrupted. Rerun the command to resume.", file=sys.stderr)
        return 130
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"Download failed. {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
