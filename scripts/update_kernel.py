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
KAIT2EN_REFS_URL = (
    "https://github.com/kaiT2en/KaiT2en-Fedora.git"
    "/info/refs?service=git-upload-pack"
)
KAIT2EN_KERNEL_PATHS = (
    "modules/apple-t2-bridge/",
    "t2-services/t2-ave/kernel/",
)
KAIT2EN_COMPARE_URL = (
    "https://api.github.com/repos/kaiT2en/KaiT2en-Fedora/compare/{base}...{head}"
)
KAIT2EN_COMMITS_URL = (
    "https://api.github.com/repos/kaiT2en/KaiT2en-Fedora/commits"
)

APPLE_T2_PREPARE_DRIVERS = """apple_t2_prepare_drivers() {
\tlocal upstream=${WORKDIR}/KaiT2en-Fedora-${KAIT2EN_COMMIT}
\tlocal bridge=${upstream}/modules/apple-t2-bridge
\tlocal video=${upstream}/t2-services/t2-ave/kernel
\tlocal dir

\tcp "${bridge}/include/linux/apple-t2-bridge.h" include/linux/ || die
\tcp -r "${bridge}/drivers/platform/x86/apple" drivers/platform/x86/ || die
\tcp "${bridge}"/drivers/usb/host/*.[ch] drivers/usb/host/ || die
\tcat "${bridge}/drivers/usb/host/Makefile" >> drivers/usb/host/Makefile || die
\tcp "${bridge}/drivers/usb/host/Kconfig" drivers/usb/host/Kconfig.apple-t2 || die
\tcp -r "${bridge}/sound/pci/apple-t2" sound/pci/ || die

\tfor dir in t2-ave t2-sidecar; do
\t\tmkdir "drivers/media/platform/${dir}" || die
\t\tcp "${video}/${dir}"/{*.[ch],Kconfig} "drivers/media/platform/${dir}/" || die
\t\tcp "${FILESDIR}/${dir}.kbuild" "drivers/media/platform/${dir}/Makefile" || die
\tdone

\teapply "${FILESDIR}/apple-t2-kbuild.patch"
}
"""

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


def split_release_patch(base_version):
    if "_p" in base_version:
        release, patch = base_version.split("_p", 1)
        return release, int(patch)
    return base_version, 0


def format_base_version(release, patch):
    if patch < 0:
        raise ValueError(f"invalid patch level: {patch}")
    return f"{release}_p{patch}" if patch else release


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


def get_latest_kait2en_sha():
    """Return the latest commit SHA from KaiT2en-Fedora's default branch."""
    payload = fetch_url(KAIT2EN_REFS_URL)
    refs = parse_git_refs(payload)
    sha = refs.get("refs/heads/main") or refs.get("HEAD")
    if not sha or not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise UpdateError("Could not resolve latest KaiT2en-Fedora commit SHA")
    return sha


def _kait2en_path_touched_since(current_sha, latest_sha, path):
    params = urllib.parse.urlencode({"path": path.rstrip("/"), "sha": latest_sha, "per_page": 1})
    commits_data = json.loads(fetch_url(f"{KAIT2EN_COMMITS_URL}?{params}").decode("utf-8"))
    if not commits_data:
        return False
    path_sha = commits_data[0].get("sha")
    if not path_sha or path_sha == current_sha:
        return False
    compare_url = KAIT2EN_COMPARE_URL.format(base=current_sha, head=path_sha)
    cmp_data = json.loads(fetch_url(compare_url).decode("utf-8"))
    return cmp_data.get("status") in ("ahead", "diverged") or cmp_data.get("ahead_by", 0) > 0


def resolve_kait2en_commit(current_sha, latest_sha):
    """Return latest_sha only if KaiT2en kernel driver paths changed since current_sha."""
    if not current_sha or current_sha == latest_sha:
        return latest_sha

    compare_url = KAIT2EN_COMPARE_URL.format(base=current_sha, head=latest_sha)
    try:
        data = json.loads(fetch_url(compare_url).decode("utf-8"))
        if data.get("status") == "identical" or data.get("total_commits") == 0:
            logging.info(
                "KaiT2en-Fedora %s..%s has no new commits; keeping KAIT2EN_COMMIT=%s",
                current_sha[:8],
                latest_sha[:8],
                current_sha,
            )
            return current_sha

        files = data.get("files")
        total_commits = data.get("total_commits", 0)
        if isinstance(files, list) and len(files) < 300 and total_commits <= 250:
            changed = [
                entry.get("filename", "")
                for entry in files
                if entry.get("filename", "").startswith(KAIT2EN_KERNEL_PATHS)
            ]
            if changed:
                logging.info(
                    "KaiT2en-Fedora %s..%s touched kernel driver paths (%s); updating KAIT2EN_COMMIT to %s",
                    current_sha[:8],
                    latest_sha[:8],
                    ", ".join(changed[:5]),
                    latest_sha,
                )
                return latest_sha
            logging.info(
                "KaiT2en-Fedora %s..%s did not touch kernel driver paths; keeping KAIT2EN_COMMIT=%s",
                current_sha[:8],
                latest_sha[:8],
                current_sha,
            )
            return current_sha

        for path in KAIT2EN_KERNEL_PATHS:
            if _kait2en_path_touched_since(current_sha, latest_sha, path):
                logging.info(
                    "KaiT2en-Fedora %s..%s touched %s; updating KAIT2EN_COMMIT to %s",
                    current_sha[:8],
                    latest_sha[:8],
                    path,
                    latest_sha,
                )
                return latest_sha
        logging.info(
            "KaiT2en-Fedora %s..%s did not touch kernel driver paths; keeping KAIT2EN_COMMIT=%s",
            current_sha[:8],
            latest_sha[:8],
            current_sha,
        )
        return current_sha
    except Exception as exc:
        logging.warning(
            "Could not filter KaiT2en-Fedora kernel paths (%s..%s: %s); updating KAIT2EN_COMMIT to %s",
            current_sha[:8],
            latest_sha[:8],
            exc,
            latest_sha,
        )
        return latest_sha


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


def transform_ebuild(content, sha, upstream_version=None):
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise UpdateError(f"Invalid t2linux patch SHA: {sha}")
    if upstream_version is not None:
        split_ebuild_revision(upstream_version)

    content = replace_once(content, r'KEYWORDS=".*?"', 'KEYWORDS="~amd64"', "KEYWORDS")
    content = re.sub(r'REQUIRED_USE="[^"]*"\n?', "", content, count=1)
    gentoo_ver_line = (
        f'# GENTOO_KERNEL_VER="{upstream_version}"\n' if upstream_version is not None else ""
    )
    content = replace_once(
        content,
        r"(GENTOO_CONFIG_P=.*?\n)",
        r"\1" + gentoo_ver_line + r'LINUX_T2_PATCHES_VER="' + sha + r'"' + "\n",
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
    require_contains(content, 'local extraversion=${PV#${PATCH_PV}}', "extraversion using PV")
    require_contains(content, 'KEYWORDS="~amd64"', "restricted KEYWORDS")
    return content


def process_ebuild(upstream_filename, sha):
    content = get_codeberg_raw_file("sys-kernel/gentoo-kernel", upstream_filename)
    upstream_version = get_ebuild_version(upstream_filename, "gentoo-kernel")
    return transform_ebuild(content, sha, upstream_version=upstream_version)


def transform_apple_t2_ebuild(content, sha, kait2en_sha, upstream_version=None):
    """Transform an upstream gentoo-kernel ebuild into t2gentoo-kernel-apple-t2."""
    if not re.fullmatch(r"[0-9a-f]{40}", kait2en_sha):
        raise UpdateError(f"Invalid KaiT2en commit SHA: {kait2en_sha}")

    content = transform_ebuild(content, sha, upstream_version=upstream_version)
    content = replace_once(
        content,
        r'(LINUX_T2_PATCHES_VER="' + re.escape(sha) + r'"\n)',
        r'\1KAIT2EN_COMMIT="' + kait2en_sha + r'"\n',
        "KaiT2en commit",
    )
    content = replace_once(
        content,
        r'DESCRIPTION="Linux kernel built with Gentoo patches and t2linux patches"',
        'DESCRIPTION="Gentoo distribution kernel for Apple T2 Macs with the KaiT2en bridge drivers"',
        "apple-t2 DESCRIPTION",
    )
    content = replace_once(
        content,
        r"(-> linux-t2-patches-\$\{LINUX_T2_PATCHES_VER\}\.tar\.gz\n)",
        r"\1\thttps://github.com/kaiT2en/KaiT2en-Fedora/archive/${KAIT2EN_COMMIT}.tar.gz\n"
        r"\t\t-> kait2en-fedora-${KAIT2EN_COMMIT}.tar.gz\n",
        "KaiT2en SRC_URI",
    )
    content = replace_once(
        content,
        r"(src_prepare\(\) \{\n)",
        APPLE_T2_PREPARE_DRIVERS + r"\n\1",
        "apple_t2_prepare_drivers definition",
    )
    content = replace_once(
        content,
        r'(\teapply "\$\{WORKDIR\}/linux-t2-patches-\$\{LINUX_T2_PATCHES_VER\}"\n)',
        r"\1\tapple_t2_prepare_drivers\n",
        "apple_t2_prepare_drivers call",
    )
    content = replace_once(
        content,
        r'myversion="-t2gentoo-dist"',
        'myversion="-t2gentoo-apple-t2-dist"',
        "apple-t2 local version",
    )
    content = replace_once(
        content,
        r'("\$\{WORKDIR\}/linux-t2-patches-\$\{LINUX_T2_PATCHES_VER\}/extra_config"\n)',
        r'\1\t\t"${FILESDIR}/apple-t2.config"\n',
        "apple-t2 extra_config",
    )

    require_contains(content, f'KAIT2EN_COMMIT="{kait2en_sha}"', "KaiT2en commit SHA")
    require_contains(
        content, "kait2en-fedora-${KAIT2EN_COMMIT}.tar.gz", "KaiT2en SRC_URI"
    )
    require_contains(content, "apple_t2_prepare_drivers", "apple-t2 driver prep")
    require_contains(content, "-t2gentoo-apple-t2-dist", "apple-t2 local version")
    require_contains(content, '"${FILESDIR}/apple-t2.config"', "apple-t2 config")
    return content


def process_apple_t2_ebuild(upstream_filename, sha, kait2en_sha):
    content = get_codeberg_raw_file("sys-kernel/gentoo-kernel", upstream_filename)
    upstream_version = get_ebuild_version(upstream_filename, "gentoo-kernel")
    return transform_apple_t2_ebuild(
        content, sha, kait2en_sha, upstream_version=upstream_version
    )


def transform_virtual(
    content,
    target_version=None,
    upstream_version=None,
    t2_base=None,
    apple_t2_base=None,
):
    target_base = (
        split_ebuild_revision(target_version)[0] if target_version else None
    )
    upstream_base = (
        split_ebuild_revision(upstream_version)[0] if upstream_version else target_base
    )

    t2_dep_ver = (
        t2_base
        if (t2_base and target_base and t2_base != target_base)
        else "${PV}"
    )
    apple_dep_ver = (
        apple_t2_base
        if (apple_t2_base and target_base and apple_t2_base != target_base)
        else "${PV}"
    )
    upstream_dep_ver = (
        upstream_base
        if (upstream_base and target_base and upstream_base != target_base)
        else "${PV}"
    )

    content = replace_once(
        content, r'KEYWORDS=".*?"', 'KEYWORDS="~amd64"', "virtual KEYWORDS"
    )
    if upstream_dep_ver != "${PV}":
        content = re.sub(
            r"(~sys-kernel/gentoo-kernel(?:-[a-z0-9]+)?-)\$\{PV\}",
            rf"\g<1>{upstream_dep_ver}",
            content,
        )
    content = replace_once(
        content,
        r"(^[ \t]*\|\| \(\n)",
        rf"\1\t\t~sys-kernel/t2gentoo-kernel-{t2_dep_ver}\n"
        rf"\t\t~sys-kernel/t2gentoo-kernel-apple-t2-{apple_dep_ver}\n",
        "virtual dist-kernel dependency alternatives",
        flags=re.MULTILINE,
    )
    require_contains(
        content,
        f"~sys-kernel/t2gentoo-kernel-{t2_dep_ver}",
        "t2gentoo virtual dependency",
    )
    require_contains(
        content,
        f"~sys-kernel/t2gentoo-kernel-apple-t2-{apple_dep_ver}",
        "t2gentoo-apple-t2 virtual dependency",
    )
    return content


def render_virtual(
    upstream_virtual_filename,
    target_version=None,
    upstream_version=None,
    t2_base=None,
    apple_t2_base=None,
):
    content = get_codeberg_raw_file("virtual/dist-kernel", upstream_virtual_filename)
    return transform_virtual(
        content,
        target_version=target_version,
        upstream_version=upstream_version,
        t2_base=t2_base,
        apple_t2_base=apple_t2_base,
    )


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
    target_release, _ = split_release_patch(base_version)
    paths = glob.glob(os.path.join(package_dir, f"{package}-{target_release}*.ebuild"))
    matches = []
    for path in paths:
        version = get_ebuild_version(path, package)
        base, _revision = split_ebuild_revision(version)
        release, _patch = split_release_patch(base)
        if release == target_release:
            matches.append(path)
    return matches


def get_latest_existing_ebuild(package_dir, package, base_version):
    existing = find_existing_ebuilds(package_dir, package, base_version)
    if not existing:
        return None, None
    latest_path = max(
        existing,
        key=lambda path: parse_version_key(get_ebuild_version(path, package)),
    )
    return latest_path, get_ebuild_version(latest_path, package)


def get_latest_base_for_release(package_dir, package, release_version):
    if not package_dir or not os.path.isdir(package_dir):
        return None
    _path, latest_version = get_latest_existing_ebuild(package_dir, package, release_version)
    if latest_version is None:
        return None
    base, _rev = split_ebuild_revision(latest_version)
    return base


def read_ebuild_var(ebuild_path, var_name):
    pattern = re.compile(rf'{re.escape(var_name)}="([^"]+)"')
    with open(ebuild_path, "r", encoding="utf-8") as handle:
        for line in handle:
            match = pattern.match(line)
            if match:
                return match.group(1)
    return None


def read_gentoo_kernel_ver(ebuild_path):
    pattern = re.compile(r'^#\s*GENTOO_KERNEL_VER="([^"]+)"')
    with open(ebuild_path, "r", encoding="utf-8") as handle:
        for line in handle:
            match = pattern.match(line)
            if match:
                return match.group(1)
    return None


def read_current_t2_sha(ebuild_path):
    return read_ebuild_var(ebuild_path, "LINUX_T2_PATCHES_VER")


def select_package_target_version(
    package_dir, package, upstream_version, expected_vars
):
    """Determine target version and whether a package needs an update."""
    upstream_base, upstream_revision = split_ebuild_revision(upstream_version)
    upstream_release, upstream_patch = split_release_patch(upstream_base)
    latest_existing, latest_version = get_latest_existing_ebuild(
        package_dir, package, upstream_release
    )

    if not latest_existing:
        empty = {var: None for var in expected_vars}
        return format_ebuild_version(upstream_base, upstream_revision), True, empty

    latest_base, latest_revision = split_ebuild_revision(latest_version)
    latest_release, latest_patch = split_release_patch(latest_base)
    current_vars = {
        var: read_ebuild_var(latest_existing, var) for var in expected_vars
    }

    recorded_gentoo_ver = read_gentoo_kernel_ver(latest_existing)
    if recorded_gentoo_ver is not None:
        rg_base, _rg_revision = split_ebuild_revision(recorded_gentoo_ver)
        _rg_release, rg_patch = split_release_patch(rg_base)
    else:
        rg_patch = min(latest_patch, upstream_patch)
        recorded_gentoo_ver = format_ebuild_version(
            format_base_version(latest_release, rg_patch), 0
        )

    patches_changed = any(
        current_vars[var] != expected for var, expected in expected_vars.items()
    )
    upstream_changed = parse_version_key(recorded_gentoo_ver) < parse_version_key(
        upstream_version
    )
    upstream_patch_changed = upstream_patch > rg_patch
    upstream_revision_changed = upstream_changed and not upstream_patch_changed

    if patches_changed or upstream_patch_changed:
        new_patch = max(latest_patch + 1, upstream_patch)
        new_revision = upstream_revision if new_patch == upstream_patch else 0
        return (
            format_ebuild_version(
                format_base_version(upstream_release, new_patch), new_revision
            ),
            True,
            current_vars,
        )

    if upstream_revision_changed:
        new_revision = max(latest_revision + 1, upstream_revision)
        return format_ebuild_version(latest_base, new_revision), True, current_vars

    return latest_version, False, current_vars


def select_target_version(kernel_dir, upstream_version, sha):
    target_version, needs_update, current_vars = select_package_target_version(
        kernel_dir,
        "t2gentoo-kernel",
        upstream_version,
        {"LINUX_T2_PATCHES_VER": sha},
    )
    return target_version, needs_update, current_vars["LINUX_T2_PATCHES_VER"]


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


def process_branch(branch, kernel_dir, virtual_dir, apple_t2_dir=None):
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
    with open(target_file, "w", encoding="utf-8") as handle:
        handle.write(content)

    target_base, _ = split_ebuild_revision(target_version)
    release, _ = split_release_patch(target_base)
    apple_base = get_latest_base_for_release(
        apple_t2_dir, "t2gentoo-kernel-apple-t2", release
    )
    virtual_content = render_virtual(
        upstream_virtual_filename,
        target_version=target_version,
        upstream_version=upstream_version,
        t2_base=target_base,
        apple_t2_base=apple_base,
    )
    virt_path = write_virtual(virtual_content, virtual_dir, target_version)

    env = build_ebuild_env()
    subprocess.run(["ebuild", target_file, "manifest"], check=True, env=env)
    subprocess.run(["ebuild", virt_path, "manifest"], check=True, env=env)

    return {
        "summary": f"Update {branch}: {os.path.basename(target_file)} (t2-patch SHA: {sha[:8]})",
        "branch": branch,
        "ebuild": os.path.basename(target_file),
        "sha": sha,
        "target_version": target_version,
        "upstream_version": upstream_version,
        "details": get_patch_commit_details(sha, base_sha=current_sha),
    }


def get_apple_t2_branches(apple_t2_dir, configured_branches):
    """Return kernel branches that should be updated for t2gentoo-kernel-apple-t2."""
    env_branches = os.environ.get("APPLE_T2_KERNEL_BRANCHES")
    if env_branches is not None:
        return [b for b in env_branches.replace(",", " ").split() if b]

    tracked = set()
    for path in glob.glob(
        os.path.join(apple_t2_dir, "t2gentoo-kernel-apple-t2-*.ebuild")
    ):
        version = get_ebuild_version(path, "t2gentoo-kernel-apple-t2")
        parts = version.split(".")
        if len(parts) >= 2:
            tracked.add(f"{parts[0]}.{parts[1]}")
    return [branch for branch in configured_branches if branch in tracked]


def process_apple_t2_branch(
    branch, apple_t2_dir, virtual_dir, kait2en_sha, kernel_dir=None
):
    """Update t2gentoo-kernel-apple-t2 for the given kernel branch if needed."""
    logging.info("Processing t2gentoo-kernel-apple-t2 branch %s", branch)
    sha = get_latest_t2_sha(branch)
    validate_patch_version(branch, sha)

    upstream_ebuild = get_highest_gentoo_version(branch)
    if not upstream_ebuild:
        raise UpdateError(f"Could not find gentoo-kernel for branch {branch}")

    upstream_version = get_ebuild_version(upstream_ebuild, "gentoo-kernel")
    latest_existing, _latest_version = get_latest_existing_ebuild(
        apple_t2_dir, "t2gentoo-kernel-apple-t2", upstream_version
    )
    current_kait2en_sha = (
        read_ebuild_var(latest_existing, "KAIT2EN_COMMIT") if latest_existing else None
    )
    effective_kait2en_sha = resolve_kait2en_commit(current_kait2en_sha, kait2en_sha)

    target_version, needs_update, current_vars = select_package_target_version(
        apple_t2_dir,
        "t2gentoo-kernel-apple-t2",
        upstream_version,
        {
            "LINUX_T2_PATCHES_VER": sha,
            "KAIT2EN_COMMIT": effective_kait2en_sha,
        },
    )

    if not needs_update:
        logging.info("t2gentoo-kernel-apple-t2 branch %s is up to date.", branch)
        return None

    target_file = os.path.join(
        apple_t2_dir, f"t2gentoo-kernel-apple-t2-{target_version}.ebuild"
    )
    logging.info(
        "Updating apple-t2 %s to %s (t2 SHA %s, KaiT2en %s)",
        branch,
        os.path.basename(target_file),
        sha,
        effective_kait2en_sha,
    )

    content = process_apple_t2_ebuild(upstream_ebuild, sha, effective_kait2en_sha)
    with open(target_file, "w", encoding="utf-8") as handle:
        handle.write(content)

    env = build_ebuild_env()
    subprocess.run(["ebuild", target_file, "manifest"], check=True, env=env)

    target_base, _ = split_ebuild_revision(target_version)
    release, _ = split_release_patch(target_base)
    t2_base = get_latest_base_for_release(kernel_dir, "t2gentoo-kernel", release)
    virt_files = get_codeberg_dir_files("virtual/dist-kernel")
    upstream_virtual_filename = find_upstream_virtual(
        virt_files, branch, upstream_version
    )
    if not upstream_virtual_filename:
        raise UpdateError(
            f"Could not find upstream virtual/dist-kernel for {branch}"
        )
    virtual_content = render_virtual(
        upstream_virtual_filename,
        target_version=target_version,
        upstream_version=upstream_version,
        t2_base=t2_base,
        apple_t2_base=target_base,
    )
    virt_path = write_virtual(virtual_content, virtual_dir, target_version)
    subprocess.run(["ebuild", virt_path, "manifest"], check=True, env=env)

    return {
        "summary": (
            f"Update apple-t2 {branch}: {os.path.basename(target_file)} "
            f"(t2: {sha[:8]}, KaiT2en: {effective_kait2en_sha[:8]})"
        ),
        "branch": branch,
        "ebuild": os.path.basename(target_file),
        "sha": sha,
        "kait2en_sha": effective_kait2en_sha,
        "details": get_patch_commit_details(
            sha, base_sha=current_vars.get("LINUX_T2_PATCHES_VER")
        ),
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
                kait2en_sha = update.get("kait2en_sha", "")
                details = update.get("details", "").strip()

                handle.write(f"=== {ebuild} ({branch}) ===\n")
                handle.write(
                    f"Patch: https://github.com/pierolenzo/linux-t2-patches/commit/{sha}\n"
                )
                if kait2en_sha:
                    handle.write(
                        f"KaiT2en: https://github.com/kaiT2en/KaiT2en-Fedora/commit/{kait2en_sha}\n"
                    )
                handle.write("\n")
                if details:
                    handle.write(f"{details}\n\n")
            else:
                handle.write(f"- {update}\n")
    logging.info("Wrote commit_message.txt with update details.")


def main(branches=None):
    kernel_dir = os.path.join(OVERLAY_DIR, "sys-kernel", "t2gentoo-kernel")
    apple_t2_dir = os.path.join(OVERLAY_DIR, "sys-kernel", "t2gentoo-kernel-apple-t2")
    virtual_dir = os.path.join(OVERLAY_DIR, "virtual", "dist-kernel")
    os.makedirs(kernel_dir, exist_ok=True)

    updates_made = []
    errors = []
    if branches is None:
        branches = get_configured_branches()

    for branch in branches:
        update = None
        try:
            update = process_branch(
                branch, kernel_dir, virtual_dir, apple_t2_dir=apple_t2_dir
            )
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

    apple_t2_branches = (
        get_apple_t2_branches(apple_t2_dir, branches)
        if os.path.isdir(apple_t2_dir)
        else []
    )
    if apple_t2_branches:
        try:
            kait2en_sha = get_latest_kait2en_sha()
        except Exception as exc:
            logging.error("Failed to resolve KaiT2en-Fedora commit: %s", exc)
            errors.append(f"t2gentoo-kernel-apple-t2: {exc}")
            kait2en_sha = None

        if kait2en_sha:
            for branch in apple_t2_branches:
                update = None
                try:
                    update = process_apple_t2_branch(
                        branch,
                        apple_t2_dir,
                        virtual_dir,
                        kait2en_sha,
                        kernel_dir=kernel_dir,
                    )
                except UpdateError as exc:
                    logging.error("apple-t2 branch %s failed: %s", branch, exc)
                    errors.append(f"apple-t2 {branch}: {exc}")
                except subprocess.CalledProcessError as exc:
                    command = " ".join(str(part) for part in exc.cmd)
                    logging.error(
                        "apple-t2 branch %s failed while running: %s", branch, command
                    )
                    errors.append(f"apple-t2 {branch}: command failed: {command}")
                except Exception as exc:
                    logging.exception("apple-t2 branch %s failed unexpectedly", branch)
                    errors.append(f"apple-t2 {branch}: unexpected error: {exc}")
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
