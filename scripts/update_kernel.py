#!/usr/bin/env python3
import glob
import json
import logging
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)

DEFAULT_BRANCHES = ("6.12", "6.18", "7.0", "7.1", "7.2")
OVERLAY_DIR = os.environ.get("GITHUB_WORKSPACE") or os.getcwd()
REQUEST_TIMEOUT = int(os.environ.get("UPDATE_KERNEL_REQUEST_TIMEOUT", "60"))
HTTP_RETRIES = int(os.environ.get("UPDATE_KERNEL_HTTP_RETRIES", "3"))
HTTP_RETRY_DELAY = float(os.environ.get("UPDATE_KERNEL_HTTP_RETRY_DELAY", "1"))
T2_PATCHES_REFS_URL = (
    "https://github.com/pierolenzo/linux-t2-patches.git"
    "/info/refs?service=git-upload-pack"
)

_api_cache = {}
_VERSION_RE = re.compile(r"^(?P<base>\d+(?:\.\d+)*(?:_p\d+)?)(?:-r(?P<revision>\d+))?$")


class UpdateError(RuntimeError):
    pass


def get_configured_branches():
    env_map = os.environ.get("KERNEL_PATCH_BRANCH_MAP")
    if env_map is not None:
        branches = []
        normalized_map = env_map.replace(",", " ")
        for item in normalized_map.split():
            if ":" in item:
                k, _v = item.split(":", 1)
                branches.append(k)
        return branches
    return list(DEFAULT_BRANCHES)


def get_ebuild_version(filename, package):
    name = os.path.basename(filename)
    prefix = f"{package}-"
    suffix = ".ebuild"
    if not name.startswith(prefix) or not name.endswith(suffix):
        raise ValueError(f"{name} is not a {package} ebuild")
    return name[len(prefix) : -len(suffix)]


def split_ebuild_revision(version):
    match = _VERSION_RE.fullmatch(version)
    if not match:
        raise ValueError(f"unsupported ebuild version: {version}")
    return match.group("base"), int(match.group("revision") or 0)


def format_ebuild_version(base, revision):
    if revision < 0:
        raise ValueError(f"invalid revision: {revision}")
    return f"{base}-r{revision}" if revision else base


def parse_version_key(version):
    base, revision = split_ebuild_revision(version)
    if "_p" in base:
        release, patch = base.split("_p", 1)
        patch = int(patch)
    else:
        release = base
        patch = 0
    release_parts = tuple(int(part) for part in release.split("."))
    return release_parts, patch, revision


def replace_once(content, pattern, replacement, description, flags=0):
    content, count = re.subn(pattern, replacement, content, flags=flags)
    if count != 1:
        raise UpdateError(
            f"Could not update {description}: expected one match, found {count}"
        )
    return content


def require_contains(content, needle, description):
    if needle not in content:
        raise UpdateError(f"Generated ebuild is missing {description}")


def fetch_url(url, headers=None):
    req_headers = {"User-Agent": "t2-overlay-updater"}
    if headers:
        req_headers.update(headers)
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token and urllib.parse.urlsplit(url).netloc == "api.github.com":
        req_headers.setdefault("Authorization", f"Bearer {token}")
    req = urllib.request.Request(url, headers=req_headers)
    last_error = None
    for attempt in range(1, HTTP_RETRIES + 1):
        try:
            with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code < 500 or attempt == HTTP_RETRIES:
                break
        except urllib.error.URLError as exc:
            last_error = exc
            if attempt == HTTP_RETRIES:
                break
        except TimeoutError as exc:
            last_error = exc
            if attempt == HTTP_RETRIES:
                break

        logging.warning(
            "Fetch attempt %d/%d failed for %s: %s",
            attempt,
            HTTP_RETRIES,
            url,
            last_error,
        )
        time.sleep(HTTP_RETRY_DELAY)

    raise UpdateError(f"Error fetching {url}: {last_error}") from last_error


def get_codeberg_dir_files(path):
    if path in _api_cache:
        return _api_cache[path]
    url = f"https://codeberg.org/api/v1/repos/gentoo/gentoo/contents/{path}?ref=master"
    try:
        data = json.loads(fetch_url(url).decode("utf-8"))
    except Exception as exc:
        raise UpdateError(f"Error fetching API {url}: {exc}") from exc

    if not isinstance(data, list):
        raise UpdateError(f"Unexpected API response for {url}")

    try:
        files = [entry["name"] for entry in data if entry["name"].endswith(".ebuild")]
    except (KeyError, TypeError) as exc:
        raise UpdateError(f"Unexpected API payload for {url}") from exc

    _api_cache[path] = files
    return files


def get_codeberg_raw_file(path, filename):
    url = f"https://codeberg.org/gentoo/gentoo/raw/branch/master/{path}/{filename}"
    try:
        return fetch_url(url).decode("utf-8")
    except Exception as exc:
        raise UpdateError(f"Error downloading {url}: {exc}") from exc


def get_patch_branch(branch):
    mapping = {}
    env_map = os.environ.get("KERNEL_PATCH_BRANCH_MAP")
    if env_map is not None:
        normalized_map = env_map.replace(",", " ")
        for item in normalized_map.split():
            if ":" in item:
                k, v = item.split(":", 1)
                mapping[k] = v

    for k in sorted(mapping.keys(), key=len, reverse=True):
        if branch == k or branch.startswith(k):
            return mapping[k]
    return branch


def parse_git_refs(payload):
    """Parse a Git Smart HTTP info/refs pkt-line payload into {ref: sha}."""
    refs = {}
    idx = 0
    length = len(payload)
    while idx + 4 <= length:
        pkt_len_hex = payload[idx : idx + 4]
        try:
            pkt_len = int(pkt_len_hex, 16)
        except ValueError as exc:
            raise UpdateError(
                f"Invalid pkt-line length in Git refs payload: {pkt_len_hex!r}"
            ) from exc
        if pkt_len == 0:
            idx += 4
            continue
        if pkt_len < 4 or idx + pkt_len > length:
            raise UpdateError("Truncated pkt-line in Git refs payload")
        line_bytes = payload[idx + 4 : idx + pkt_len]
        idx += pkt_len

        if line_bytes.startswith(b"#"):
            continue
        line = line_bytes.split(b"\x00", 1)[0].decode("utf-8", errors="replace").strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) == 2:
            sha, ref_name = parts
            refs[ref_name] = sha
    return refs


def get_latest_t2_sha(branch):
    git_branch = get_patch_branch(branch)
    payload = fetch_url(T2_PATCHES_REFS_URL)
    refs = parse_git_refs(payload)
    sha = refs.get(f"refs/heads/{git_branch}")
    if not sha:
        raise UpdateError(f"No t2linux branch found for {git_branch}")
    return sha


def parse_kver(version_content):
    match = re.search(r"(?:KVER\s*=\s*)?([0-9]+(?:\.[0-9]+)+)", version_content.strip())
    if not match:
        raise UpdateError(f"Could not parse kernel version from version file: {version_content!r}")
    kver = match.group(1)
    parts = kver.split(".")
    if len(parts) >= 2:
        return f"{parts[0]}.{parts[1]}"
    return kver


def get_t2_patch_kver(sha):
    url = f"https://raw.githubusercontent.com/pierolenzo/linux-t2-patches/{sha}/version"
    try:
        content = fetch_url(url).decode("utf-8")
        return parse_kver(content)
    except Exception as exc:
        raise UpdateError(f"Could not fetch or parse version file for patch {sha}: {exc}") from exc


def validate_patch_version(branch, sha):
    patch_kver = get_t2_patch_kver(sha)
    if patch_kver != branch:
        raise UpdateError(
            f"Version mismatch for branch '{branch}': patch commit {sha[:8]} targets "
            f"kernel {patch_kver}, not {branch}. Please check KERNEL_PATCH_BRANCH_MAP "
            f"or the patch branch on GitHub."
        )
    logging.info(
        "Validated patch commit %s targets matching kernel %s for branch %s",
        sha[:8],
        patch_kver,
        branch,
    )


def get_highest_branch_ebuild(files, package, branch):
    prefix = f"{package}-{branch}."
    branch_ebuilds = [filename for filename in files if filename.startswith(prefix)]
    if not branch_ebuilds:
        return None

    try:
        return max(
            branch_ebuilds,
            key=lambda filename: parse_version_key(
                get_ebuild_version(filename, package)
            ),
        )
    except ValueError as exc:
        raise UpdateError(
            f"Could not parse upstream {package} ebuild version: {exc}"
        ) from exc


def get_highest_gentoo_version(branch):
    files = get_codeberg_dir_files("sys-kernel/gentoo-kernel")
    return get_highest_branch_ebuild(files, "gentoo-kernel", branch)


def transform_ebuild(content, sha):
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise UpdateError(f"Invalid t2linux patch SHA: {sha}")

    content = replace_once(content, r'KEYWORDS=".*?"', 'KEYWORDS="~amd64"', "KEYWORDS")
    content = re.sub(r'REQUIRED_USE="[^"]*"\n?', "", content, count=1)
    content = replace_once(
        content,
        r"(GENTOO_CONFIG_P=.*?)\n",
        r'\1\nLINUX_T2_PATCHES_VER="' + sha + r'"\n',
        "t2linux patch version",
    )

    replacement = (
        "\n\t"
        "https://github.com/pierolenzo/linux-t2-patches/archive/${LINUX_T2_PATCHES_VER}.tar.gz"
        "\n\t\t\t-> linux-t2-patches-${LINUX_T2_PATCHES_VER}.tar.gz\\1"
    )
    content = replace_once(
        content,
        r"(\n[ \t]*verify-sig\? \(\n[ \t]*https://(?:cdn\.)?kernel\.org/pub/linux/kernel/)",
        replacement,
        "t2linux patch SRC_URI",
    )

    content = replace_once(
        content,
        r"https://www\.kernel\.org/",
        "https://www.kernel.org/\n\thttps://t2linux.org/",
        "HOMEPAGE",
    )
    content = replace_once(
        content,
        r'DESCRIPTION="Linux kernel built with Gentoo patches"',
        'DESCRIPTION="Linux kernel built with Gentoo patches and t2linux patches"',
        "DESCRIPTION",
    )

    amd64_match = re.search(
        r"amd64\)\s*\n(\s*cp\s+.*?\.config\s+\|\|\s+die)", content
    )
    if not amd64_match:
        raise UpdateError("Could not find amd64 config copy command in upstream ebuild")
    amd64_cp_cmd = amd64_match.group(1).strip()

    replacement_case = f"""case ${{ARCH}} in
\tamd64)
\t\t{amd64_cp_cmd}
\t\t;;
\t*)
\t\tdie "Unsupported arch ${{ARCH}}"
\t\t;;
esac"""
    content = replace_once(
        content,
        r"case \$\{ARCH\} in.*?esac",
        replacement_case,
        "ARCH config selection",
        flags=re.DOTALL,
    )

    content = replace_once(
        content,
        r'(eapply "\$\{WORKDIR\}/\$\{PATCHSET\}".*?\n)',
        r'\1\teapply "${WORKDIR}/linux-t2-patches-${LINUX_T2_PATCHES_VER}"' + "\n",
        "t2linux eapply",
    )
    content = replace_once(
        content,
        r'myversion="-gentoo-dist"',
        'myversion="-t2gentoo-dist"',
        "local version",
    )
    content = replace_once(
        content,
        r'local extraversion=\$\{PV\#\$\{PATCH_PV\}\}',
        'local extraversion=${PVR#${PATCH_PV}}',
        "extraversion using PVR",
    )
    content = replace_once(
        content,
        r'("\$\{dist_conf_path\}"/6\.12\+\.config)',
        r"\1"
        + "\n\t\t"
        + r'"${WORKDIR}/linux-t2-patches-${LINUX_T2_PATCHES_VER}/extra_config"',
        "t2linux extra_config",
    )

    content = re.sub(r"\tlocal biendian=false\n", "", content, count=1)
    content = re.sub(
        r"\t# this covers ppc64 and aarch64_be only for now\n\tif \[\[ \$\{biendian\}.*?fi\n\n",
        "",
        content,
        count=1,
        flags=re.DOTALL,
    )

    require_contains(content, f'LINUX_T2_PATCHES_VER="{sha}"', "t2linux patch SHA")
    require_contains(
        content, "linux-t2-patches-${LINUX_T2_PATCHES_VER}.tar.gz", "t2linux SRC_URI"
    )
    require_contains(
        content,
        'eapply "${WORKDIR}/linux-t2-patches-${LINUX_T2_PATCHES_VER}"',
        "t2linux eapply",
    )
    require_contains(
        content,
        '"${WORKDIR}/linux-t2-patches-${LINUX_T2_PATCHES_VER}/extra_config"',
        "t2linux extra_config",
    )
    require_contains(content, 'KEYWORDS="~amd64"', "restricted KEYWORDS")
    return content


def process_ebuild(upstream_filename, sha):
    content = get_codeberg_raw_file("sys-kernel/gentoo-kernel", upstream_filename)
    return transform_ebuild(content, sha)


def transform_virtual(content):
    content = replace_once(
        content, r'KEYWORDS=".*?"', 'KEYWORDS="~amd64"', "virtual KEYWORDS"
    )
    content = replace_once(
        content,
        r"(^[ \t]*\|\| \(\n)",
        r"\1\t\t~sys-kernel/t2gentoo-kernel-${PV}\n",
        "virtual dist-kernel dependency alternatives",
        flags=re.MULTILINE,
    )
    require_contains(
        content, "~sys-kernel/t2gentoo-kernel-${PV}", "t2gentoo virtual dependency"
    )
    return content


def render_virtual(upstream_virtual_filename):
    content = get_codeberg_raw_file("virtual/dist-kernel", upstream_virtual_filename)
    return transform_virtual(content)


def write_virtual(content, virtual_dir, target_version):
    virtual_path = os.path.join(virtual_dir, f"dist-kernel-{target_version}.ebuild")
    os.makedirs(virtual_dir, exist_ok=True)
    with open(virtual_path, "w", encoding="utf-8") as handle:
        handle.write(content)
    return virtual_path


def process_virtual(upstream_virtual_filename, virtual_dir, target_version):
    return write_virtual(
        render_virtual(upstream_virtual_filename), virtual_dir, target_version
    )


def find_existing_ebuilds(package_dir, package, base_version):
    paths = glob.glob(os.path.join(package_dir, f"{package}-{base_version}*.ebuild"))
    matches = []
    for path in paths:
        version = get_ebuild_version(path, package)
        base, _revision = split_ebuild_revision(version)
        if base == base_version:
            matches.append(path)
    return matches


def read_current_t2_sha(ebuild_path):
    with open(ebuild_path, "r", encoding="utf-8") as handle:
        for line in handle:
            match = re.match(r'LINUX_T2_PATCHES_VER="([^"]+)"', line)
            if match:
                return match.group(1)
    return None


def select_target_version(kernel_dir, upstream_version, sha):
    upstream_base, upstream_revision = split_ebuild_revision(upstream_version)
    existing_ebuilds = find_existing_ebuilds(
        kernel_dir, "t2gentoo-kernel", upstream_base
    )

    if not existing_ebuilds:
        return format_ebuild_version(upstream_base, upstream_revision), True, None

    latest_existing = max(
        existing_ebuilds,
        key=lambda path: parse_version_key(get_ebuild_version(path, "t2gentoo-kernel")),
    )
    latest_version = get_ebuild_version(latest_existing, "t2gentoo-kernel")
    _latest_base, latest_revision = split_ebuild_revision(latest_version)
    current_sha = read_current_t2_sha(latest_existing)

    if latest_revision < upstream_revision:
        return (
            format_ebuild_version(upstream_base, upstream_revision),
            True,
            current_sha,
        )
    if current_sha != sha:
        return (
            format_ebuild_version(upstream_base, latest_revision + 1),
            True,
            current_sha,
        )
    return latest_version, False, current_sha


def find_upstream_virtual(virt_files, branch, upstream_version):
    upstream_virtual_filename = f"dist-kernel-{upstream_version}.ebuild"
    if upstream_virtual_filename in virt_files:
        return upstream_virtual_filename
    return get_highest_branch_ebuild(virt_files, "dist-kernel", branch)


def build_ebuild_env(environ=None):
    """Return a copy of the environment without GitHub auth tokens for Portage."""
    source = os.environ if environ is None else environ
    return {
        key: value
        for key, value in source.items()
        if key not in ("GITHUB_TOKEN", "GH_TOKEN")
    }


def process_branch(branch, kernel_dir, virtual_dir):
    logging.info("Processing branch %s", branch)
    sha = get_latest_t2_sha(branch)
    validate_patch_version(branch, sha)

    upstream_ebuild = get_highest_gentoo_version(branch)
    if not upstream_ebuild:
        raise UpdateError(f"Could not find gentoo-kernel for branch {branch}")

    upstream_version = get_ebuild_version(upstream_ebuild, "gentoo-kernel")
    target_version, needs_update, current_sha = select_target_version(
        kernel_dir, upstream_version, sha
    )

    if not needs_update:
        logging.info("Branch %s is up to date.", branch)
        return None

    target_file = os.path.join(kernel_dir, f"t2gentoo-kernel-{target_version}.ebuild")
    logging.info(
        "Updating %s to %s with SHA %s",
        branch,
        os.path.basename(target_file),
        sha,
    )
    if current_sha and current_sha != sha:
        logging.info("Previous t2linux patch SHA for %s was %s", branch, current_sha)

    virt_files = get_codeberg_dir_files("virtual/dist-kernel")
    upstream_virtual_filename = find_upstream_virtual(
        virt_files, branch, upstream_version
    )
    if not upstream_virtual_filename:
        raise UpdateError(f"Could not find upstream virtual/dist-kernel for {branch}")

    content = process_ebuild(upstream_ebuild, sha)
    virtual_content = render_virtual(upstream_virtual_filename)

    with open(target_file, "w", encoding="utf-8") as handle:
        handle.write(content)
    virt_path = write_virtual(virtual_content, virtual_dir, target_version)

    env = build_ebuild_env()
    subprocess.run(["ebuild", target_file, "manifest"], check=True, env=env)
    subprocess.run(["ebuild", virt_path, "manifest"], check=True, env=env)

    return {
        "summary": f"Update {branch}: {os.path.basename(target_file)} (t2-patch SHA: {sha[:8]})",
        "branch": branch,
        "ebuild": os.path.basename(target_file),
        "sha": sha,
        "details": get_patch_commit_details(sha, base_sha=current_sha),
    }


def get_patch_commit_details(sha, base_sha=None):
    """Fetch commit message details for the given linux-t2-patches commit dynamically.

    If base_sha is provided, it retrieves all commits between base_sha and sha
    via the GitHub Compare API so that no intermediate driver updates are lost.
    """
    headers = {"User-Agent": "t2-overlay-updater"}
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"

    # Try Compare API first if base_sha is available and different
    if base_sha and base_sha != sha:
        compare_url = f"https://api.github.com/repos/pierolenzo/linux-t2-patches/compare/{base_sha}...{sha}"
        try:
            req = urllib.request.Request(compare_url, headers=headers)
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                commits = data.get("commits", [])
                if commits:
                    messages = [c.get("commit", {}).get("message", "").strip() for c in commits]
                    valid_messages = [m for m in messages if m]
                    if valid_messages:
                        return "\n\n---\n\n".join(valid_messages)
        except Exception as exc:
            logging.debug("Could not compare %s...%s via GitHub API: %s", base_sha, sha, exc)

    # Fallback to single commit details
    commit_url = f"https://api.github.com/repos/pierolenzo/linux-t2-patches/commits/{sha}"
    try:
        req = urllib.request.Request(commit_url, headers=headers)
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("commit", {}).get("message", "").strip()
    except Exception as exc:
        logging.debug("Could not fetch commit details for %s from GitHub API: %s", sha, exc)
        return ""


def write_commit_message(updates_made):
    with open(
        os.path.join(OVERLAY_DIR, "commit_message.txt"), "w", encoding="utf-8"
    ) as handle:
        handle.write("sys-kernel/t2gentoo-kernel: auto-update ebuilds and t2 patches\n\n")
        for update in updates_made:
            if isinstance(update, dict):
                branch = update.get("branch", "")
                ebuild = update.get("ebuild", "")
                sha = update.get("sha", "")
                details = update.get("details", "").strip()

                handle.write(f"=== {ebuild} ({branch}) ===\n")
                handle.write(f"Patch: https://github.com/pierolenzo/linux-t2-patches/commit/{sha}\n\n")
                if details:
                    handle.write(f"{details}\n\n")
            else:
                handle.write(f"- {update}\n")
    logging.info("Wrote commit_message.txt with update details.")


def main(branches=None):
    kernel_dir = os.path.join(OVERLAY_DIR, "sys-kernel", "t2gentoo-kernel")
    virtual_dir = os.path.join(OVERLAY_DIR, "virtual", "dist-kernel")
    os.makedirs(kernel_dir, exist_ok=True)

    updates_made = []
    errors = []
    if branches is None:
        branches = get_configured_branches()

    for branch in branches:
        update = None
        try:
            update = process_branch(branch, kernel_dir, virtual_dir)
        except UpdateError as exc:
            logging.error("Branch %s failed: %s", branch, exc)
            errors.append(f"{branch}: {exc}")
        except subprocess.CalledProcessError as exc:
            command = " ".join(str(part) for part in exc.cmd)
            logging.error("Branch %s failed while running: %s", branch, command)
            errors.append(f"{branch}: command failed: {command}")
        except Exception as exc:
            logging.exception("Branch %s failed unexpectedly", branch)
            errors.append(f"{branch}: unexpected error: {exc}")
        if update:
            updates_made.append(update)

    if errors:
        logging.error("Update failed for %d branch(es):", len(errors))
        for error in errors:
            logging.error("  %s", error)
        return 1

    if updates_made:
        write_commit_message(updates_made)
    return 0


if __name__ == "__main__":
    sys.exit(main())
