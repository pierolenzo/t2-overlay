#!/usr/bin/env python3
import json
import os
import sys
import tempfile
import urllib.error
import unittest
import unittest.mock
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parent))
import update_kernel


VALID_SHA = "a" * 40
OLD_SHA = "b" * 40


def json_bytes(obj):
    return json.dumps(obj).encode("utf-8")


UPSTREAM_EBUILD = """# Copyright 2020-2026 Gentoo Authors
EAPI=8

GENTOO_CONFIG_P=gentoo-kernel-config-g19
DESCRIPTION="Linux kernel built with Gentoo patches"
HOMEPAGE="
\thttps://wiki.gentoo.org/wiki/Project:Distribution_Kernel
\thttps://www.kernel.org/
"
SRC_URI+="
\thttps://cdn.kernel.org/pub/linux/kernel/v$(ver_cut 1).x/${BASE_P}.tar.xz
\tverify-sig? (
\t\thttps://cdn.kernel.org/pub/linux/kernel/v$(ver_cut 1).x/sha256sums.asc
\t)
"

KEYWORDS="~amd64 ~arm64"
REQUIRED_USE="arm64? ( foo )"

src_prepare() {
\teapply "${WORKDIR}/patch-${PATCH_PV}"
\teapply "${WORKDIR}/${PATCHSET}"

\tcase ${ARCH} in
\t\tamd64)
\t\t\tcp amd64.config .config || die
\t\t\t;;
\t\tarm64)
\t\t\tcp arm64.config .config || die
\t\t\t;;
\tesac

\tlocal myversion="-gentoo-dist"
\tlocal extraversion=${PV#${PATCH_PV}}
\tlocal dist_conf_path="${WORKDIR}/${GENTOO_CONFIG_P}"
\tlocal merge_configs=(
\t\t"${T}"/version.config
\t\t"${dist_conf_path}"/base.config
\t\t"${dist_conf_path}"/6.12+.config
\t)
}
"""


UPSTREAM_VIRTUAL = """EAPI=8

DESCRIPTION="Virtual to depend on any Distribution Kernel"
SLOT="0/${PVR}"
KEYWORDS="~amd64 ~arm64"

RDEPEND="
\t|| (
\t\t~sys-kernel/gentoo-kernel-${PV}
\t\t~sys-kernel/gentoo-kernel-bin-${PV}
\t)
"
"""


class VersionTests(unittest.TestCase):
    def test_parse_version_key_orders_patch_and_revision(self):
        self.assertGreater(
            update_kernel.parse_version_key("6.12.91-r1"),
            update_kernel.parse_version_key("6.12.91"),
        )
        self.assertGreater(
            update_kernel.parse_version_key("6.12.91_p1"),
            update_kernel.parse_version_key("6.12.91-r9"),
        )

    def test_highest_branch_ebuild_understands_revisions(self):
        files = [
            "gentoo-kernel-6.12.90.ebuild",
            "gentoo-kernel-6.12.91.ebuild",
            "gentoo-kernel-6.12.91-r1.ebuild",
            "gentoo-kernel-6.12.91_p1.ebuild",
            "gentoo-kernel-6.13.1.ebuild",
        ]
        self.assertEqual(
            update_kernel.get_highest_branch_ebuild(files, "gentoo-kernel", "6.12"),
            "gentoo-kernel-6.12.91_p1.ebuild",
        )

    def test_select_target_version_adopts_upstream_revision(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            existing = Path(tmpdir) / "t2gentoo-kernel-6.12.91.ebuild"
            existing.write_text(f'LINUX_T2_PATCHES_VER="{VALID_SHA}"\n', encoding="utf-8")

            target, needs_update, current_sha = update_kernel.select_target_version(
                tmpdir, "6.12.91-r1", VALID_SHA
            )

        self.assertEqual(target, "6.12.91-r1")
        self.assertTrue(needs_update)
        self.assertEqual(current_sha, VALID_SHA)

    def test_select_target_version_bumps_patch_for_new_sha(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            existing = Path(tmpdir) / "t2gentoo-kernel-6.12.91-r1.ebuild"
            existing.write_text(f'LINUX_T2_PATCHES_VER="{OLD_SHA}"\n', encoding="utf-8")

            target, needs_update, current_sha = update_kernel.select_target_version(
                tmpdir, "6.12.91-r1", VALID_SHA
            )

        self.assertEqual(target, "6.12.91_p1")
        self.assertTrue(needs_update)
        self.assertEqual(current_sha, OLD_SHA)

    def test_select_target_version_handles_upstream_and_overlay_patch_suffixes(self):
        # 1. Upstream introduces _p1 on clean base -> adopts 6.12.91_p1
        with tempfile.TemporaryDirectory() as tmpdir:
            existing = Path(tmpdir) / "t2gentoo-kernel-6.12.91.ebuild"
            existing.write_text(
                '# GENTOO_KERNEL_VER="6.12.91"\n'
                f'LINUX_T2_PATCHES_VER="{OLD_SHA}"\n',
                encoding="utf-8",
            )

            target, needs_update, _current_sha = update_kernel.select_target_version(
                tmpdir, "6.12.91_p1", VALID_SHA
            )
            self.assertEqual(target, "6.12.91_p1")
            self.assertTrue(needs_update)

        # 2. Overlay already at _p2 (from t2 patches on 6.12.91) when upstream releases _p1 -> bumps to _p3
        with tempfile.TemporaryDirectory() as tmpdir:
            existing = Path(tmpdir) / "t2gentoo-kernel-6.12.91_p2.ebuild"
            existing.write_text(
                '# GENTOO_KERNEL_VER="6.12.91"\n'
                f'LINUX_T2_PATCHES_VER="{VALID_SHA}"\n',
                encoding="utf-8",
            )

            target, needs_update, _current_sha = update_kernel.select_target_version(
                tmpdir, "6.12.91_p1", VALID_SHA
            )
            self.assertEqual(target, "6.12.91_p3")
            self.assertTrue(needs_update)

        # 3. Same upstream _p1 and same SHA -> up to date
        with tempfile.TemporaryDirectory() as tmpdir:
            existing = Path(tmpdir) / "t2gentoo-kernel-6.12.91_p3.ebuild"
            existing.write_text(
                '# GENTOO_KERNEL_VER="6.12.91_p1"\n'
                f'LINUX_T2_PATCHES_VER="{VALID_SHA}"\n',
                encoding="utf-8",
            )

            target, needs_update, _current_sha = update_kernel.select_target_version(
                tmpdir, "6.12.91_p1", VALID_SHA
            )
            self.assertEqual(target, "6.12.91_p3")
            self.assertFalse(needs_update)

            # 4. Upstream packaging revbump on same _p1 -> _p3-r1
            target, needs_update, _current_sha = update_kernel.select_target_version(
                tmpdir, "6.12.91_p1-r1", VALID_SHA
            )
            self.assertEqual(target, "6.12.91_p3-r1")
            self.assertTrue(needs_update)

            # 5. Next t2 patch change resets -r and increments _p -> _p4
            (Path(tmpdir) / "t2gentoo-kernel-6.12.91_p3-r1.ebuild").write_text(
                '# GENTOO_KERNEL_VER="6.12.91_p1-r1"\n'
                f'LINUX_T2_PATCHES_VER="{OLD_SHA}"\n',
                encoding="utf-8",
            )
            target, needs_update, _current_sha = update_kernel.select_target_version(
                tmpdir, "6.12.91_p1-r1", VALID_SHA
            )
            self.assertEqual(target, "6.12.91_p4")
            self.assertTrue(needs_update)


class TransformTests(unittest.TestCase):
    def test_transform_ebuild_adds_t2_bits_and_restricts_keywords(self):
        generated = update_kernel.transform_ebuild(UPSTREAM_EBUILD, VALID_SHA)

        self.assertIn(f'LINUX_T2_PATCHES_VER="{VALID_SHA}"', generated)
        self.assertIn('KEYWORDS="~amd64"', generated)
        self.assertIn("linux-t2-patches-${LINUX_T2_PATCHES_VER}.tar.gz", generated)
        self.assertIn(
            'eapply "${WORKDIR}/linux-t2-patches-${LINUX_T2_PATCHES_VER}"',
            generated,
        )
        self.assertIn(
            '"${WORKDIR}/linux-t2-patches-${LINUX_T2_PATCHES_VER}/extra_config"',
            generated,
        )
        self.assertIn('myversion="-t2gentoo-dist"', generated)
        self.assertIn('local extraversion=${PV#${PATCH_PV}}', generated)
        self.assertNotIn('PVR#${PATCH_PV}', generated)
        self.assertIn('cp amd64.config .config || die', generated)
        self.assertNotIn("REQUIRED_USE=", generated)

    def test_transform_ebuild_preserves_legacy_and_new_fedora_config_paths(self):
        legacy_upstream = UPSTREAM_EBUILD.replace(
            "cp amd64.config .config || die",
            'cp "${WORKDIR}/kernel-${CONFIG_VER}/kernel-x86_64-fedora.config" .config || die',
        )
        legacy_gen = update_kernel.transform_ebuild(legacy_upstream, VALID_SHA)
        self.assertIn(
            'cp "${WORKDIR}/kernel-${CONFIG_VER}/kernel-x86_64-fedora.config" .config || die',
            legacy_gen,
        )

        new_upstream = UPSTREAM_EBUILD.replace(
            "cp amd64.config .config || die",
            'cp "${WORKDIR}/fedora-kernel-config-${CONFIG_VER}/kernel-x86_64-fedora.config" .config || die',
        )
        new_gen = update_kernel.transform_ebuild(new_upstream, VALID_SHA)
        self.assertIn(
            'cp "${WORKDIR}/fedora-kernel-config-${CONFIG_VER}/kernel-x86_64-fedora.config" .config || die',
            new_gen,
        )

    def test_transform_ebuild_supports_cdn_and_direct_kernel_org_urls(self):
        gen_cdn = update_kernel.transform_ebuild(UPSTREAM_EBUILD, VALID_SHA)
        self.assertIn("linux-t2-patches-${LINUX_T2_PATCHES_VER}.tar.gz", gen_cdn)

        direct_upstream = UPSTREAM_EBUILD.replace(
            "https://cdn.kernel.org/pub/linux/kernel/v$(ver_cut 1).x/sha256sums.asc",
            "https://kernel.org/pub/linux/kernel/v$(ver_cut 1).x/sha256sums.asc",
        )
        gen_direct = update_kernel.transform_ebuild(direct_upstream, VALID_SHA)
        self.assertIn("linux-t2-patches-${LINUX_T2_PATCHES_VER}.tar.gz", gen_direct)

    def test_transform_ebuild_fails_when_upstream_shape_changes(self):
        broken = UPSTREAM_EBUILD.replace('\teapply "${WORKDIR}/${PATCHSET}"\n', "")
        with self.assertRaises(update_kernel.UpdateError):
            update_kernel.transform_ebuild(broken, VALID_SHA)

        no_amd64 = UPSTREAM_EBUILD.replace("cp amd64.config .config || die", "echo noop")
        with self.assertRaises(update_kernel.UpdateError):
            update_kernel.transform_ebuild(no_amd64, VALID_SHA)

    def test_transform_virtual_adds_t2_dependency(self):
        generated = update_kernel.transform_virtual(UPSTREAM_VIRTUAL)

        self.assertIn('KEYWORDS="~amd64"', generated)
        self.assertIn("~sys-kernel/t2gentoo-kernel-${PV}", generated)
        self.assertIn("~sys-kernel/t2gentoo-kernel-apple-t2-${PV}", generated)

    def test_transform_virtual_handles_diverged_patch_levels(self):
        generated = update_kernel.transform_virtual(
            UPSTREAM_VIRTUAL,
            target_version="7.3.9_p1",
            upstream_version="7.3.9",
            t2_base="7.3.9",
            apple_t2_base="7.3.9_p1",
        )

        self.assertIn("~sys-kernel/t2gentoo-kernel-7.3.9\n", generated)
        self.assertIn("~sys-kernel/t2gentoo-kernel-apple-t2-${PV}\n", generated)
        self.assertIn("~sys-kernel/gentoo-kernel-7.3.9\n", generated)
        self.assertIn("~sys-kernel/gentoo-kernel-bin-7.3.9\n", generated)

    def test_transform_ebuild_records_upstream_gentoo_kernel_ver(self):
        generated = update_kernel.transform_ebuild(
            UPSTREAM_EBUILD, VALID_SHA, upstream_version="7.3.9_p1"
        )
        self.assertIn('# GENTOO_KERNEL_VER="7.3.9_p1"', generated)


class BranchConfigTests(unittest.TestCase):
    def setUp(self):
        self.original_map = os.environ.get("KERNEL_PATCH_BRANCH_MAP")

    def tearDown(self):
        if self.original_map is None:
            os.environ.pop("KERNEL_PATCH_BRANCH_MAP", None)
        else:
            os.environ["KERNEL_PATCH_BRANCH_MAP"] = self.original_map

    def test_default_uses_default_branches(self):
        os.environ.pop("KERNEL_PATCH_BRANCH_MAP", None)
        self.assertEqual(
            update_kernel.get_configured_branches(),
            list(update_kernel.DEFAULT_BRANCHES),
        )

    def test_configured_branches_from_map(self):
        os.environ["KERNEL_PATCH_BRANCH_MAP"] = "7.0:main 7.1:main 6.18:6.18"
        self.assertEqual(
            update_kernel.get_configured_branches(),
            ["7.0", "7.1", "6.18"],
        )

    def test_configured_branches_from_map_with_commas(self):
        os.environ["KERNEL_PATCH_BRANCH_MAP"] = "7.0:main,7.1:main, 6.18:6.18"
        self.assertEqual(
            update_kernel.get_configured_branches(),
            ["7.0", "7.1", "6.18"],
        )

    def test_configured_branches_empty_map(self):
        os.environ["KERNEL_PATCH_BRANCH_MAP"] = ""
        self.assertEqual(
            update_kernel.get_configured_branches(),
            [],
        )


def _pkt_line(text):
    data = text.encode("utf-8")
    return f"{len(data) + 4:04x}".encode("ascii") + data


class GetLatestT2ShaTests(unittest.TestCase):
    def test_parse_git_refs_handles_capabilities_and_flush(self):
        payload = (
            _pkt_line("# service=git-upload-pack\n")
            + b"0000"
            + _pkt_line(f"{VALID_SHA} HEAD\x00symref=HEAD:refs/heads/main\n")
            + _pkt_line(f"{OLD_SHA} refs/heads/6.18\n")
            + _pkt_line(f"{VALID_SHA} refs/heads/main\n")
            + b"0000"
        )
        refs = update_kernel.parse_git_refs(payload)
        self.assertEqual(refs["HEAD"], VALID_SHA)
        self.assertEqual(refs["refs/heads/6.18"], OLD_SHA)
        self.assertEqual(refs["refs/heads/main"], VALID_SHA)

    def test_parse_git_refs_rejects_invalid_pkt_line(self):
        with self.assertRaises(update_kernel.UpdateError):
            update_kernel.parse_git_refs(b"zzzzbad")

    @unittest.mock.patch("update_kernel.fetch_url")
    def test_get_latest_t2_sha_non_v7(self, mock_fetch_url):
        mock_fetch_url.return_value = (
            _pkt_line("# service=git-upload-pack\n")
            + b"0000"
            + _pkt_line(f"{OLD_SHA} refs/heads/6.12\n")
            + b"0000"
        )
        sha = update_kernel.get_latest_t2_sha("6.12")
        self.assertEqual(sha, OLD_SHA)
        mock_fetch_url.assert_called_once_with(update_kernel.T2_PATCHES_REFS_URL)

    @unittest.mock.patch("update_kernel.fetch_url")
    def test_get_latest_t2_sha_v7(self, mock_fetch_url):
        original_map = os.environ.get("KERNEL_PATCH_BRANCH_MAP")
        os.environ["KERNEL_PATCH_BRANCH_MAP"] = "7:main"
        try:
            mock_fetch_url.return_value = (
                _pkt_line("# service=git-upload-pack\n")
                + b"0000"
                + _pkt_line(f"{VALID_SHA} refs/heads/main\n")
                + b"0000"
            )
            for version in ("7.0", "7.1", "7"):
                mock_fetch_url.reset_mock()
                sha = update_kernel.get_latest_t2_sha(version)
                self.assertEqual(sha, VALID_SHA)
                mock_fetch_url.assert_called_once_with(
                    update_kernel.T2_PATCHES_REFS_URL
                )
        finally:
            if original_map is None:
                os.environ.pop("KERNEL_PATCH_BRANCH_MAP", None)
            else:
                os.environ["KERNEL_PATCH_BRANCH_MAP"] = original_map

    @unittest.mock.patch("update_kernel.fetch_url")
    def test_get_latest_t2_sha_missing_branch_raises(self, mock_fetch_url):
        mock_fetch_url.return_value = b"0000"
        with self.assertRaises(update_kernel.UpdateError):
            update_kernel.get_latest_t2_sha("6.12")


class GetPatchBranchTests(unittest.TestCase):
    def setUp(self):
        self.original_map = os.environ.get("KERNEL_PATCH_BRANCH_MAP")

    def tearDown(self):
        if self.original_map is None:
            os.environ.pop("KERNEL_PATCH_BRANCH_MAP", None)
        else:
            os.environ["KERNEL_PATCH_BRANCH_MAP"] = self.original_map

    def test_default_mapping(self):
        os.environ.pop("KERNEL_PATCH_BRANCH_MAP", None)
        self.assertEqual(update_kernel.get_patch_branch("7.0"), "7.0")
        self.assertEqual(update_kernel.get_patch_branch("7.1"), "7.1")
        self.assertEqual(update_kernel.get_patch_branch("7"), "7")
        self.assertEqual(update_kernel.get_patch_branch("6.12"), "6.12")

    def test_custom_mapping(self):
        os.environ["KERNEL_PATCH_BRANCH_MAP"] = "7.0:main 7.1:custom-branch 6.18:main"
        self.assertEqual(update_kernel.get_patch_branch("7.0"), "main")
        self.assertEqual(update_kernel.get_patch_branch("7.1"), "custom-branch")
        self.assertEqual(update_kernel.get_patch_branch("6.18"), "main")
        self.assertEqual(update_kernel.get_patch_branch("6.12"), "6.12")

    def test_empty_mapping(self):
        os.environ["KERNEL_PATCH_BRANCH_MAP"] = ""
        self.assertEqual(update_kernel.get_patch_branch("7.0"), "7.0")
        self.assertEqual(update_kernel.get_patch_branch("7.1"), "7.1")

    def test_longest_prefix_wins(self):
        os.environ["KERNEL_PATCH_BRANCH_MAP"] = "7:main 7.1:specific-branch"
        self.assertEqual(update_kernel.get_patch_branch("7.0"), "main")
        self.assertEqual(update_kernel.get_patch_branch("7.1"), "specific-branch")

    def test_comma_separated_mapping(self):
        os.environ["KERNEL_PATCH_BRANCH_MAP"] = "7:main, 6.18:6.18"
        self.assertEqual(update_kernel.get_patch_branch("7.0"), "main")
        self.assertEqual(update_kernel.get_patch_branch("6.18"), "6.18")
        self.assertEqual(update_kernel.get_patch_branch("6.12"), "6.12")


class FetchTests(unittest.TestCase):
    @unittest.mock.patch("time.sleep")
    @unittest.mock.patch("urllib.request.urlopen")
    def test_get_codeberg_dir_files_retries_transient_5xx(self, mock_urlopen, _mock_sleep):
        url = (
            "https://codeberg.org/api/v1/repos/gentoo/gentoo/contents/"
            "virtual/dist-kernel?ref=master"
        )
        transient = urllib.error.HTTPError(url, 504, "Gateway Time-out", {}, None)
        success_response = unittest.mock.MagicMock()
        success_response.__enter__.return_value.read.return_value = (
            b'[{"name":"dist-kernel-6.12.1.ebuild"}]'
        )
        mock_urlopen.side_effect = [transient, success_response]

        files = update_kernel.get_codeberg_dir_files("virtual/dist-kernel")
        self.assertEqual(files, ["dist-kernel-6.12.1.ebuild"])
        self.assertEqual(mock_urlopen.call_count, 2)

    @unittest.mock.patch("time.sleep")
    @unittest.mock.patch("urllib.request.urlopen")
    def test_get_codeberg_dir_files_does_not_retry_client_error(
        self, mock_urlopen, _mock_sleep
    ):
        url = (
            "https://codeberg.org/api/v1/repos/gentoo/gentoo/contents/"
            "virtual/dist-kernel?ref=master"
        )
        client_error = urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        mock_urlopen.side_effect = client_error

        with self.assertRaises(update_kernel.UpdateError):
            update_kernel.get_codeberg_dir_files("virtual/dist-kernel")
        self.assertEqual(mock_urlopen.call_count, 1)

    @unittest.mock.patch("urllib.request.urlopen")
    def test_fetch_url_does_not_send_token_to_raw_github(self, mock_urlopen):
        success_response = unittest.mock.MagicMock()
        success_response.__enter__.return_value.read.return_value = b"KVER=7.3.6\n"
        mock_urlopen.return_value = success_response

        with unittest.mock.patch.dict(
            os.environ, {"GITHUB_TOKEN": "repo-scoped-token"}, clear=False
        ):
            update_kernel.fetch_url(
                "https://raw.githubusercontent.com/pierolenzo/linux-t2-patches/main/version"
            )

        req = mock_urlopen.call_args.args[0]
        self.assertNotIn("Authorization", req.headers)

    @unittest.mock.patch("urllib.request.urlopen")
    def test_fetch_url_sends_token_only_to_api_github(self, mock_urlopen):
        success_response = unittest.mock.MagicMock()
        success_response.__enter__.return_value.read.return_value = b"{}"
        mock_urlopen.return_value = success_response

        with unittest.mock.patch.dict(
            os.environ, {"GITHUB_TOKEN": "token-value"}, clear=False
        ):
            update_kernel.fetch_url(
                "https://api.github.com/repos/pierolenzo/linux-t2-patches/commits/main"
            )

        req = mock_urlopen.call_args.args[0]
        self.assertEqual(req.headers.get("Authorization"), "Bearer token-value")


class PatchVersionValidationTests(unittest.TestCase):
    def test_parse_kver_variants(self):
        self.assertEqual(update_kernel.parse_kver("KVER=7.2.10\n"), "7.2")
        self.assertEqual(update_kernel.parse_kver("KVER=7.3"), "7.3")
        self.assertEqual(update_kernel.parse_kver("KVER=7.3-rc7\n"), "7.3")
        self.assertEqual(update_kernel.parse_kver("KVER = 6.18.56"), "6.18")
        self.assertEqual(update_kernel.parse_kver("7.2.5\n"), "7.2")

    def test_parse_kver_invalid(self):
        with self.assertRaises(update_kernel.UpdateError):
            update_kernel.parse_kver("invalid_string_without_version")

    @unittest.mock.patch("update_kernel.get_t2_patch_kver")
    def test_validate_patch_version_success(self, mock_get_kver):
        mock_get_kver.return_value = "7.2"
        # Should not raise
        update_kernel.validate_patch_version("7.2", VALID_SHA)
        mock_get_kver.assert_called_once_with(VALID_SHA)

    @unittest.mock.patch("update_kernel.get_t2_patch_kver")
    def test_validate_patch_version_mismatch(self, mock_get_kver):
        mock_get_kver.return_value = "7.3"
        with self.assertRaises(update_kernel.UpdateError) as ctx:
            update_kernel.validate_patch_version("7.2", VALID_SHA)
        self.assertIn("Version mismatch for branch '7.2'", str(ctx.exception))
        self.assertIn("targets kernel 7.3, not 7.2", str(ctx.exception))

    @unittest.mock.patch("update_kernel.validate_patch_version")
    @unittest.mock.patch("update_kernel.get_latest_t2_sha")
    def test_process_branch_validates_version_before_ebuild_generation(
        self, mock_get_sha, mock_validate
    ):
        mock_get_sha.return_value = VALID_SHA
        mock_validate.side_effect = update_kernel.UpdateError("Mismatch aborted")

        with self.assertRaises(update_kernel.UpdateError):
            update_kernel.process_branch("7.2", "/fake/dir", "/fake/virt")

        mock_validate.assert_called_once_with("7.2", VALID_SHA)


class EbuildEnvTests(unittest.TestCase):
    def test_build_ebuild_env_strips_github_tokens(self):
        env = update_kernel.build_ebuild_env(
            {
                "PATH": "/usr/bin",
                "KERNEL_PATCH_BRANCH_MAP": "7.3:main",
                "GITHUB_TOKEN": "secret-gh-token",
                "GH_TOKEN": "secret-pat",
            }
        )
        self.assertEqual(
            env,
            {
                "PATH": "/usr/bin",
                "KERNEL_PATCH_BRANCH_MAP": "7.3:main",
            },
        )

    @unittest.mock.patch("update_kernel.get_patch_commit_details", return_value="ok")
    @unittest.mock.patch("subprocess.run")
    @unittest.mock.patch("update_kernel.get_codeberg_raw_file")
    @unittest.mock.patch("update_kernel.get_codeberg_dir_files")
    @unittest.mock.patch("update_kernel.get_highest_gentoo_version")
    @unittest.mock.patch("update_kernel.validate_patch_version")
    @unittest.mock.patch("update_kernel.get_latest_t2_sha")
    def test_process_branch_does_not_pass_tokens_to_ebuild(
        self,
        mock_get_sha,
        _mock_validate,
        mock_highest_gentoo,
        mock_dir_files,
        mock_raw_file,
        mock_run,
        _mock_details,
    ):
        mock_get_sha.return_value = VALID_SHA
        mock_highest_gentoo.return_value = "gentoo-kernel-7.3.5.ebuild"
        mock_dir_files.return_value = ["dist-kernel-7.3.5.ebuild"]
        mock_raw_file.side_effect = [UPSTREAM_EBUILD, UPSTREAM_VIRTUAL]

        with tempfile.TemporaryDirectory() as tmpdir:
            kernel_dir = Path(tmpdir) / "sys-kernel" / "t2gentoo-kernel"
            virtual_dir = Path(tmpdir) / "virtual" / "dist-kernel"
            kernel_dir.mkdir(parents=True)
            virtual_dir.mkdir(parents=True)

            with unittest.mock.patch.dict(
                os.environ,
                {
                    "GITHUB_TOKEN": "secret-gh-token",
                    "GH_TOKEN": "secret-pat",
                    "KERNEL_PATCH_BRANCH_MAP": "7.3:main",
                },
                clear=False,
            ):
                result = update_kernel.process_branch(
                    "7.3", str(kernel_dir), str(virtual_dir)
                )

        self.assertIsNotNone(result)
        self.assertEqual(mock_run.call_count, 2)
        for call in mock_run.call_args_list:
            passed_env = call.kwargs["env"]
            self.assertNotIn("GITHUB_TOKEN", passed_env)
            self.assertNotIn("GH_TOKEN", passed_env)
            self.assertEqual(passed_env.get("KERNEL_PATCH_BRANCH_MAP"), "7.3:main")


class AppleT2KernelTests(unittest.TestCase):
    @unittest.mock.patch("update_kernel.fetch_url")
    def test_get_latest_kait2en_sha_resolves_main(self, mock_fetch_url):
        mock_fetch_url.return_value = (
            _pkt_line("# service=git-upload-pack\n")
            + b"0000"
            + _pkt_line(f"{OLD_SHA} HEAD\x00symref=HEAD:refs/heads/main\n")
            + _pkt_line(f"{VALID_SHA} refs/heads/main\n")
            + b"0000"
        )
        sha = update_kernel.get_latest_kait2en_sha()
        self.assertEqual(sha, VALID_SHA)
        mock_fetch_url.assert_called_once_with(update_kernel.KAIT2EN_REFS_URL)

    @unittest.mock.patch("update_kernel.fetch_url")
    def test_get_latest_kait2en_sha_raises_when_missing(self, mock_fetch_url):
        mock_fetch_url.return_value = b"0000"
        with self.assertRaises(update_kernel.UpdateError):
            update_kernel.get_latest_kait2en_sha()

    def test_transform_apple_t2_ebuild_adds_bridge_drivers(self):
        generated = update_kernel.transform_apple_t2_ebuild(
            UPSTREAM_EBUILD, VALID_SHA, OLD_SHA
        )

        self.assertIn(f'LINUX_T2_PATCHES_VER="{VALID_SHA}"', generated)
        self.assertIn(f'KAIT2EN_COMMIT="{OLD_SHA}"', generated)
        self.assertIn("KaiT2en bridge drivers", generated)
        self.assertIn("kait2en-fedora-${KAIT2EN_COMMIT}.tar.gz", generated)
        self.assertIn("apple_t2_prepare_drivers()", generated)
        self.assertIn("\tapple_t2_prepare_drivers\n", generated)
        self.assertIn('myversion="-t2gentoo-apple-t2-dist"', generated)
        self.assertIn('local extraversion=${PV#${PATCH_PV}}', generated)
        self.assertNotIn('PVR#${PATCH_PV}', generated)
        self.assertIn('"${FILESDIR}/apple-t2.config"', generated)

    def test_select_package_target_version_bumps_on_kait2en_change(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            existing = Path(tmpdir) / "t2gentoo-kernel-apple-t2-7.3.6.ebuild"
            existing.write_text(
                f'LINUX_T2_PATCHES_VER="{VALID_SHA}"\n'
                f'KAIT2EN_COMMIT="{OLD_SHA}"\n',
                encoding="utf-8",
            )

            target, needs_update, _current = update_kernel.select_package_target_version(
                tmpdir,
                "t2gentoo-kernel-apple-t2",
                "7.3.6",
                {
                    "LINUX_T2_PATCHES_VER": VALID_SHA,
                    "KAIT2EN_COMMIT": VALID_SHA,
                },
            )

        self.assertEqual(target, "7.3.6_p1")
        self.assertTrue(needs_update)

    @unittest.mock.patch("update_kernel.fetch_url")
    def test_resolve_kait2en_commit_skips_non_kernel_changes(self, mock_fetch_url):
        mock_fetch_url.return_value = (
            b'{"status":"ahead","total_commits":2,"files":['
            b'{"filename":"website/data/features.yml"},'
            b'{"filename":"apps/t2-touchbar/src/main.rs"}]}'
        )
        resolved = update_kernel.resolve_kait2en_commit(OLD_SHA, VALID_SHA)
        self.assertEqual(resolved, OLD_SHA)

    @unittest.mock.patch("update_kernel.fetch_url")
    def test_resolve_kait2en_commit_updates_on_bridge_or_ave_changes(self, mock_fetch_url):
        mock_fetch_url.return_value = (
            b'{"status":"ahead","total_commits":1,"files":['
            b'{"filename":"modules/apple-t2-bridge/drivers/usb/host/vhci.c"}]}'
        )
        self.assertEqual(update_kernel.resolve_kait2en_commit(OLD_SHA, VALID_SHA), VALID_SHA)

        mock_fetch_url.return_value = (
            b'{"status":"ahead","total_commits":1,"files":['
            b'{"filename":"t2-services/t2-ave/kernel/t2-ave/ave.c"}]}'
        )
        self.assertEqual(update_kernel.resolve_kait2en_commit(OLD_SHA, VALID_SHA), VALID_SHA)

    @unittest.mock.patch("update_kernel.fetch_url")
    def test_resolve_kait2en_commit_falls_back_to_path_api_when_truncated(self, mock_fetch_url):
        many_files = [{"filename": f"website/file{i}.md"} for i in range(300)]
        mock_fetch_url.side_effect = [
            json_bytes({"status": "ahead", "total_commits": 10, "files": many_files}),
            json_bytes([{"sha": VALID_SHA}]),
            json_bytes({"status": "behind", "ahead_by": 0}),
            json_bytes([{"sha": VALID_SHA}]),
            json_bytes({"status": "ahead", "ahead_by": 1}),
        ]
        self.assertEqual(update_kernel.resolve_kait2en_commit(OLD_SHA, VALID_SHA), VALID_SHA)

    @unittest.mock.patch("update_kernel.get_patch_commit_details", return_value="ok")
    @unittest.mock.patch("subprocess.run")
    @unittest.mock.patch("update_kernel.get_codeberg_raw_file")
    @unittest.mock.patch("update_kernel.get_codeberg_dir_files")
    @unittest.mock.patch("update_kernel.get_highest_gentoo_version")
    @unittest.mock.patch("update_kernel.validate_patch_version")
    @unittest.mock.patch("update_kernel.get_latest_t2_sha")
    @unittest.mock.patch("update_kernel.resolve_kait2en_commit")
    def test_process_apple_t2_branch_updates_with_filtered_commit_and_syncs_virtual(
        self,
        mock_resolve_kait2en,
        mock_get_sha,
        _mock_validate,
        mock_highest_gentoo,
        mock_dir_files,
        mock_raw_file,
        mock_run,
        _mock_details,
    ):
        with tempfile.TemporaryDirectory() as tmpdir:
            kernel_dir = Path(tmpdir) / "sys-kernel" / "t2gentoo-kernel"
            apple_dir = Path(tmpdir) / "sys-kernel" / "t2gentoo-kernel-apple-t2"
            virtual_dir = Path(tmpdir) / "virtual" / "dist-kernel"
            kernel_dir.mkdir(parents=True)
            apple_dir.mkdir(parents=True)
            virtual_dir.mkdir(parents=True)

            (kernel_dir / "t2gentoo-kernel-7.3.9.ebuild").write_text(
                '# GENTOO_KERNEL_VER="7.3.9"\n'
                f'LINUX_T2_PATCHES_VER="{OLD_SHA}"\n',
                encoding="utf-8",
            )
            (apple_dir / "t2gentoo-kernel-apple-t2-7.3.9.ebuild").write_text(
                '# GENTOO_KERNEL_VER="7.3.9"\n'
                f'LINUX_T2_PATCHES_VER="{OLD_SHA}"\n'
                f'KAIT2EN_COMMIT="{OLD_SHA}"\n',
                encoding="utf-8",
            )

            mock_get_sha.return_value = OLD_SHA
            mock_highest_gentoo.return_value = "gentoo-kernel-7.3.9.ebuild"

            # 1) KaiT2en non-kernel commit -> skip update
            mock_resolve_kait2en.return_value = OLD_SHA
            skipped = update_kernel.process_apple_t2_branch(
                "7.3", str(apple_dir), str(virtual_dir), VALID_SHA, kernel_dir=str(kernel_dir)
            )
            self.assertIsNone(skipped)
            mock_run.assert_not_called()

            # 2) KaiT2en kernel driver commit -> bumps to 7.3.9_p1 and syncs dist-kernel-7.3.9_p1
            mock_resolve_kait2en.return_value = VALID_SHA
            mock_dir_files.return_value = ["dist-kernel-7.3.9.ebuild"]
            mock_raw_file.side_effect = [UPSTREAM_EBUILD, UPSTREAM_VIRTUAL]
            result = update_kernel.process_apple_t2_branch(
                "7.3", str(apple_dir), str(virtual_dir), VALID_SHA, kernel_dir=str(kernel_dir)
            )
            self.assertIsNotNone(result)
            self.assertEqual(result["ebuild"], "t2gentoo-kernel-apple-t2-7.3.9_p1.ebuild")
            virt_text = (virtual_dir / "dist-kernel-7.3.9_p1.ebuild").read_text(encoding="utf-8")
            self.assertIn("~sys-kernel/t2gentoo-kernel-7.3.9\n", virt_text)
            self.assertIn("~sys-kernel/t2gentoo-kernel-apple-t2-${PV}\n", virt_text)
            self.assertIn("~sys-kernel/gentoo-kernel-7.3.9\n", virt_text)

    @unittest.mock.patch("update_kernel.fetch_url")
    def test_resolve_kait2en_commit_falls_back_on_api_error(self, mock_fetch_url):
        mock_fetch_url.side_effect = update_kernel.UpdateError("rate limited")
        self.assertEqual(update_kernel.resolve_kait2en_commit(OLD_SHA, VALID_SHA), VALID_SHA)

    def test_select_package_target_version_creates_new_minor_release(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            existing = Path(tmpdir) / "t2gentoo-kernel-apple-t2-7.3.6.ebuild"
            existing.write_text(
                f'LINUX_T2_PATCHES_VER="{VALID_SHA}"\n'
                f'KAIT2EN_COMMIT="{OLD_SHA}"\n',
                encoding="utf-8",
            )

            target, needs_update, _current = update_kernel.select_package_target_version(
                tmpdir,
                "t2gentoo-kernel-apple-t2",
                "7.3.8",
                {
                    "LINUX_T2_PATCHES_VER": VALID_SHA,
                    "KAIT2EN_COMMIT": OLD_SHA,
                },
            )

        self.assertEqual(target, "7.3.8")
        self.assertTrue(needs_update)

    def test_get_apple_t2_branches_infers_from_existing_ebuilds(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            (Path(tmpdir) / "t2gentoo-kernel-apple-t2-7.3.6.ebuild").touch()
            with unittest.mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("APPLE_T2_KERNEL_BRANCHES", None)
                branches = update_kernel.get_apple_t2_branches(
                    tmpdir, ["6.18", "7.3"]
                )
        self.assertEqual(branches, ["7.3"])


if __name__ == "__main__":
    unittest.main()
