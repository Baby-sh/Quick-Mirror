"""Build the Pages site with VRChat's listing template engine and public release URLs."""
import argparse
import base64
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from urllib.error import HTTPError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
BUILDER = ROOT / ".builder"
REVISION = "cb31c3b5d17d1070d7741c61de2ca1b219224039"
DIST = ROOT / "dist"


def run(*command):
    subprocess.run(command, cwd=ROOT, check=True)


def prepare_builder():
    if not BUILDER.exists():
        run("git", "clone", "--no-checkout",
            "https://github.com/vrchat-community/package-list-action.git", BUILDER)
    run("git", "-C", BUILDER, "checkout", "--detach", REVISION)
    project = BUILDER / "PackageBuilder/PackageBuilder.csproj"
    # Upstream pins Scriban 5.5.0. Upgrade the disposable checkout, not the template.
    run("dotnet", "add", project, "package", "Scriban", "--version", "7.7.0", "--no-restore")
    run("dotnet", "build", project, "-f", "net8.0", "-v:q", "-m:2")
    return project


def release_assets(pages):
    for page in pages:
        for release in page:
            if release["draft"] or release["prerelease"]:
                continue
            for asset in release["assets"]:
                if asset["state"] != "uploaded" or not asset["name"].endswith(".zip"):
                    continue
                version = release["tag_name"].removeprefix("quick-mirror-")
                if not release["tag_name"].startswith("quick-mirror-") or not re.fullmatch(r"\d+\.\d+\.\d+", version):
                    continue
                if asset["name"] != f"io.github.baby-sh.quick-mirror-{version}.zip":
                    continue
                digest = asset.get("digest") or ""
                if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
                    raise ValueError("GitHub release asset has no verified SHA-256 digest")
                yield asset["browser_download_url"], (version, digest[7:])


def previous_listing(url):
    try:
        with urlopen(url, timeout=30) as response:
            return json.load(response)
    except HTTPError as error:
        if error.code != 404:
            raise
        return None


def validate(source, expected, assets=None, previous=None):
    feed = json.loads((DIST / "index.json").read_text(encoding="utf-8"))
    if any(feed[key] != source[key] for key in ("name", "id", "url")):
        raise ValueError("Generated listing identity does not match source.json")
    html = (DIST / "index.html").read_text(encoding="utf-8")
    if "{{" in html or feed["url"] not in html or not all(
        (DIST / name).is_file() for name in (source["bannerUrl"], "icon.png", "app.js", "styles.css", "manrope.woff2")
    ):
        raise ValueError("Unrendered template, missing repository URL or missing banner")
    found = set()
    for name, package in feed["packages"].items():
        if not package["versions"] or name not in html:
            raise ValueError(f"Missing website entry for {name}")
        for version, manifest in package["versions"].items():
            if manifest["name"] != name or manifest["version"] != version:
                raise ValueError(f"Manifest mismatch: {name} {version}")
            if not re.fullmatch(r"[a-fA-F0-9]{64}", manifest["zipSHA256"]):
                raise ValueError(f"Missing checksum: {name} {version}")
            if assets and manifest["url"] in assets:
                if name != "io.github.baby-sh.quick-mirror" or assets[manifest["url"]] != (version, manifest["zipSHA256"]):
                    raise ValueError(f"GitHub asset does not match package: {name} {version}")
                author = manifest.get("author", {})
                if author.get("name") != "Baby_sh" or not author.get("email") or not manifest.get("license"):
                    raise ValueError("Missing creator information or license")
            found.add(manifest["url"])
    if expected != found:
        raise ValueError(f"Unexpected or missing ZIPs: {expected ^ found}")
    if previous:
        if feed["id"] != previous["id"]:
            raise ValueError("Published listing ID changed")
        for name, package in previous["packages"].items():
            for version, old in package["versions"].items():
                current = feed["packages"].get(name, {}).get("versions", {}).get(version)
                if not current or any(current[key] != old[key] for key in ("url", "zipSHA256")):
                    raise ValueError(f"Published version changed or disappeared: {name} {version}")
    print(f"Validated {len(feed['packages'])} packages, {len(found)} releases: {DIST}")


def standalone_preview():
    """Embed local resources for preview panes that only expose the HTML file."""
    def data(name, mime):
        encoded = base64.b64encode((DIST / name).read_bytes()).decode("ascii")
        return f"data:{mime};base64,{encoded}"

    html = (DIST / "index.html").read_text(encoding="utf-8")
    css = (DIST / "styles.css").read_text(encoding="utf-8")
    js = (DIST / "app.js").read_text(encoding="utf-8")
    html = html.replace('<link rel="stylesheet" href="./styles.css">', f"<style>{css}</style>")
    html = html.replace('<script defer src="./app.js"></script>', "")
    html = html.replace("</body>", f"<script>{js}</script></body>")
    for name, mime in (("Eye_Banner.png", "image/png"), ("icon.png", "image/png"),
                       ("manrope.woff2", "font/woff2"), ("index.json", "application/json")):
        html = html.replace("./" + name, data(name, mime))
    (ROOT / "preview.html").write_text(html, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--preview", action="store_true", help="Also write a standalone preview.html")
    parser.add_argument("--pages-url")
    parser.add_argument("--repository")
    parser.add_argument("--releases", type=Path, help="Paginated gh api --slurp JSON")
    args = parser.parse_args()
    source = json.loads((ROOT / "source.json").read_text(encoding="utf-8"))
    if args.pages_url:
        source["url"] = args.pages_url.rstrip("/") + "/index.json"
    if args.repository:
        source["infoLink"]["url"] = "https://github.com/" + args.repository
    urls = {url for package in source["packages"] for url in package["releases"]}
    assets = {}
    if args.releases:
        assets = dict(release_assets(json.loads(args.releases.read_text(encoding="utf-8"))))
        urls.update(assets)
        if not assets:
            raise ValueError("No stable Quick Mirror ZIP. Keep Pages unpublished until first release.")
    for url in urls | {source["url"]}:
        if urlsplit(url).scheme != "https" or not urlsplit(url).hostname:
            raise ValueError(f"Expected HTTPS URL: {url}")
    # Builder reads IDs from each ZIP's root package.json, not from the URL.
    source["packages"] = [{"releases": sorted(urls)}] if urls else []
    project = prepare_builder()
    with tempfile.TemporaryDirectory() as temp:
        stage = Path(temp)
        shutil.copytree(ROOT / "Website", stage / "Website")
        (stage / "source.json").write_text(json.dumps(source), encoding="utf-8")
        # Terminal mode rebuilds every version and renders into dist without editing Website.
        run("dotnet", "run", "--project", project, "--no-build", "-f", "net8.0", "--",
            "BuildMultiPackageListing", "--host", "Terminal", "--root", BUILDER,
            "--package-listing-source-folder", stage, "--list-publish-directory", DIST)
    validate(source, urls, assets, previous_listing(source["url"]) if args.pages_url else None)
    if args.preview:
        standalone_preview()


if __name__ == "__main__":
    main()
