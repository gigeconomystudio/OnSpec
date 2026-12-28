# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The compiled profile database: built into shards with a signed manifest, fetched by shard for
the parts this computer has, checked before use, and read back as profiles."""
import json
import os
import shutil
import tempfile
import unittest

from onspec import database, ed25519, index
from onspec.model import Gpu
from onspec.profiles import ProfileSet, load_profiles

SECRET = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
PUBLIC = bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
CHIP = ('schema = 1\nkind = "gpu"\nname = "Chip"\n\n[match]\npci = ["10de:2204", "10de:2205"]\n\n'
        '[facts.tjmax_c]\nvalue = 93\nstatus = "claimed"\nsource = "https://example.com/chip"\n')
DOCK = 'schema = 1\nkind = "device"\nname = "Dock"\n\n[match]\nusb = ["291a:8392"]\n'


class Ed25519Tests(unittest.TestCase):
    """RFC 8032's own test vectors."""
    def test_public_key_and_signature_match_the_rfc(self):
        self.assertEqual(ed25519.public_key(SECRET), PUBLIC)
        self.assertEqual(ed25519.sign(SECRET, b"").hex(),
                         "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
                         "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b")
        secret = bytes.fromhex("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb")
        self.assertEqual(ed25519.public_key(secret).hex(),
                         "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c")
        self.assertEqual(ed25519.sign(secret, b"\x72").hex(),
                         "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
                         "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00")

    def test_verify_accepts_only_the_signed_message_from_the_signer(self):
        sig = ed25519.sign(SECRET, b"manifest")
        self.assertTrue(ed25519.verify(PUBLIC, b"manifest", sig))
        self.assertFalse(ed25519.verify(PUBLIC, b"manifesT", sig))
        self.assertFalse(ed25519.verify(PUBLIC, b"manifest", sig[:-1] + bytes([sig[-1] ^ 1])))
        self.assertFalse(ed25519.verify(ed25519.public_key(b"\x01" * 32), b"manifest", sig))

    def test_verify_refuses_nonsense_instead_of_raising(self):
        self.assertFalse(ed25519.verify(PUBLIC, b"m", b"short"))
        self.assertFalse(ed25519.verify(b"short", b"m", b"\x00" * 64))
        self.assertFalse(ed25519.verify(b"\xff" * 32, b"m", b"\xff" * 64))


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.src, self.out, self.cache = (os.path.join(self.tmp.name, d) for d in ("src", "out", "cache"))
        self.put("gpu/pci/10de/2204.toml", CHIP)
        self.put("device/usb/291a/8392.toml", DOCK)
        # These tests are of a database past the size where all of it is fetched (SmallDatabaseTests).
        from unittest import mock
        whole = mock.patch.object(database, "WHOLE_SHARDS", 0)
        whole.start()
        self.addCleanup(whole.stop)

    def put(self, rel, text):
        os.makedirs(os.path.dirname(os.path.join(self.src, rel)), exist_ok=True)
        with open(os.path.join(self.src, rel), "w") as f:
            f.write(text)

    def build(self, version="2026.12.23.1", names=None):
        return database.build(self.src, self.out, version, SECRET, names=names or {}, expires="2099-12-31")

    def sign_again(self, change):
        """The built manifest with change(manifest) applied, signed with the real key: what only
        OnSpec's own key holder could put on the host."""
        manifest = json.loads(self.read("v1/manifest.json"))
        change(manifest)
        raw = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
        with open(os.path.join(self.out, "v1", "manifest.json"), "wb") as f:
            f.write(raw)
        with open(os.path.join(self.out, "v1", "manifest.json.sig"), "w") as f:
            f.write(ed25519.sign(SECRET, raw).hex())

    def read(self, rel):
        """What a web server would answer for a path under the built database."""
        try:
            with open(os.path.join(self.out, rel), "rb") as f:
                return f.read()
        except OSError:
            return None

    def fetch(self, keys, get=None):
        return database.fetch(keys, self.cache, get or self.read, PUBLIC)


class BuildTests(Case):
    def test_a_profile_is_in_the_shard_of_each_of_its_keys(self):
        self.build()
        for key in ("gpu:pci:10de:2204", "gpu:pci:10de:2205"):
            shard = json.loads(self.read(f"v1/shards/{index.shard(key)}.json"))
            self.assertEqual(shard["profiles"]["gpu/pci/10de/2204.toml"], CHIP)

    def test_the_manifest_names_each_shards_hash_and_is_signed(self):
        import hashlib
        manifest = self.build()
        raw = self.read("v1/manifest.json")
        self.assertEqual(json.loads(raw), manifest)
        self.assertEqual((manifest["schema"], manifest["version"]), (1, "2026.12.23.1"))
        self.assertEqual(len(manifest["shards"]), 3)
        for name, digest in manifest["shards"].items():
            self.assertEqual(hashlib.sha256(self.read(f"v1/shards/{name}.json")).hexdigest(), digest)
        self.assertTrue(ed25519.verify(PUBLIC, raw, bytes.fromhex(self.read("v1/manifest.json.sig").decode())))

    def test_name_only_parts_are_one_line_in_their_shard(self):
        self.build(names={"device:usb:1234:5678": "A mouse"})
        shard = json.loads(self.read(f"v1/shards/{index.shard('device:usb:1234:5678')}.json"))
        self.assertEqual(shard["names"], "device:usb:1234:5678\tA mouse\n")

    def test_a_broken_or_misplaced_profile_stops_the_build(self):
        self.put("device/thing.toml", DOCK.replace("291a:8392", "1111:2222"))
        with self.assertRaises(ValueError) as e:
            self.build()
        self.assertIn("belongs at device/usb/1111/2222.toml", str(e.exception))
        self.assertIsNone(self.read("v1/manifest.json"))

    def test_the_same_profiles_build_the_same_bytes(self):
        self.build()
        first = {rel: self.read(rel) for rel in ("v1/manifest.json", "v1/manifest.json.sig")}
        self.build()
        self.assertEqual(first, {rel: self.read(rel) for rel in first})


class FetchTests(Case):
    def test_only_the_shards_of_this_computers_parts_are_fetched(self):
        self.build()
        asked = []
        self.assertEqual(self.fetch(["gpu:pci:10de:2204"], get=lambda rel: asked.append(rel) or self.read(rel)),
                         "2026.12.23.1")
        self.assertEqual(asked, ["v1/manifest.json", "v1/manifest.json.sig",
                                 f"v1/shards/{index.shard('gpu:pci:10de:2204')}.json"])
        [chip] = database.load(self.cache)
        self.assertEqual((chip.name, chip.facts["tjmax_c"].value), ("Chip", 93))

    def test_a_part_the_database_has_no_shard_for_asks_for_nothing_more(self):
        self.build()
        asked = []
        self.fetch(["storage:model:nobody has this"], get=lambda rel: asked.append(rel) or self.read(rel))
        self.assertEqual(asked, ["v1/manifest.json", "v1/manifest.json.sig"])
        self.assertEqual(database.load(self.cache), [])

    def test_a_shard_that_has_not_changed_is_not_fetched_again(self):
        self.build()
        self.fetch(["gpu:pci:10de:2204"])
        self.build(version="2026.12.24.1")
        asked = []
        self.assertEqual(self.fetch(["gpu:pci:10de:2204"], get=lambda rel: asked.append(rel) or self.read(rel)),
                         "2026.12.24.1")
        self.assertEqual(asked, ["v1/manifest.json", "v1/manifest.json.sig"])
        self.assertEqual(database.version(self.cache), "2026.12.24.1")

    def test_a_manifest_signed_by_someone_else_is_refused_and_the_cache_kept(self):
        self.build()
        self.fetch(["gpu:pci:10de:2204"])
        database.build(self.src, self.out, "2027.1.1.1", b"\x07" * 32, expires="2099-12-31")
        with self.assertRaises(database.Refused):
            self.fetch(["gpu:pci:10de:2204"])
        self.assertEqual(database.version(self.cache), "2026.12.23.1")
        self.assertEqual(len(database.load(self.cache)), 1)

    def test_a_shard_that_does_not_match_the_manifest_is_refused(self):
        self.build()
        name = f"v1/shards/{index.shard('gpu:pci:10de:2204')}.json"
        tampered = self.read(name).replace(b"93", b"193")
        with self.assertRaises(database.Refused):
            self.fetch(["gpu:pci:10de:2204"], get=lambda rel: tampered if rel == name else self.read(rel))
        self.assertEqual(database.load(self.cache), [])

    def test_an_older_database_never_replaces_a_newer_one(self):
        self.build(version="2026.12.24.1")
        self.fetch(["gpu:pci:10de:2204"])
        self.build(version="2026.12.23.9")
        with self.assertRaises(database.Refused):
            self.fetch(["gpu:pci:10de:2204"])
        self.assertEqual(database.version(self.cache), "2026.12.24.1")

    def test_offline_keeps_what_was_cached(self):
        self.build()
        self.fetch(["gpu:pci:10de:2204"])
        with self.assertRaises(database.Refused):
            self.fetch(["gpu:pci:10de:2204"], get=lambda rel: None)
        self.assertEqual(len(database.load(self.cache)), 1)

    def test_a_profile_this_onspec_finds_broken_is_left_out(self):
        self.build()
        self.fetch(["gpu:pci:10de:2204"])
        [shard] = [n for n in os.listdir(os.path.join(self.cache, "shards"))]
        path = os.path.join(self.cache, "shards", shard)
        data = json.load(open(path))
        data["profiles"]["gpu/pci/10de/2204.toml"] = CHIP.replace('status = "claimed"', 'status = "made up"')
        json.dump(data, open(path, "w"))
        self.assertEqual(database.load(self.cache), [])

    def test_a_name_only_part_is_a_profile_that_just_names_it(self):
        self.build(names={"device:usb:1234:5678": "A mouse", "gpu:pci:10de:2204": "A worse name",
                          "not a key": "Nothing"})
        self.fetch(["device:usb:1234:5678", "gpu:pci:10de:2204"])
        ps = ProfileSet(database.load(self.cache))
        mouse = ps.for_usb("1234:5678")
        self.assertEqual((mouse.name, mouse.facts, mouse.path), ("A mouse", {}, "device/usb/1234/5678.toml"))
        self.assertEqual(ps.for_gpu(Gpu(bus_id="0", vendor_id="10de", device_id="2204")).name, "Chip")

    def test_a_name_with_markup_or_hidden_characters_is_left_out(self):
        bad = {"device:usb:0001:0001": "<img src=x>", "device:usb:0001:0002": "Mouse\u202egnp.exe",
               "device:usb:0001:0003": "x" * 121, "device:usb:0001:0004": "A fine mouse"}
        self.build(names=bad)
        self.fetch(list(bad))
        self.assertEqual([p.name for p in database.load(self.cache)], ["A fine mouse"])

    def test_names_come_back_for_the_parts_asked_about(self):
        self.build(names={"device:usb:1234:5678": "A mouse"})
        self.fetch(["device:usb:1234:5678"])
        self.assertEqual(database.names(self.cache), {"device:usb:1234:5678": "A mouse"})


class CommandTests(Case):
    def run_cli(self, argv, env):
        import contextlib
        import io
        from unittest import mock
        from onspec.cli import main
        out = io.StringIO()
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            return main(argv), out.getvalue()

    def test_the_build_command_writes_a_database_signed_with_the_key_in_the_environment(self):
        code, out = self.run_cli(["database", "build", self.src, "--out", self.out, "--version", "2026.12.23.1",
                                  "--expires", "2099-12-31"],
                                 {"ONSPEC_DATABASE_KEY": SECRET.hex()})
        self.assertEqual(code, 0, out)
        self.assertIn("2026.12.23.1", out)
        self.assertEqual(self.fetch(["gpu:pci:10de:2204"]), "2026.12.23.1")

    def test_the_build_command_never_runs_without_a_key(self):
        code, out = self.run_cli(["database", "build", self.src, "--out", self.out, "--version", "2026.12.23.1",
                                  "--expires", "2099-12-31"],
                                 {"ONSPEC_DATABASE_KEY": ""})
        self.assertEqual(code, 1)
        self.assertIn("ONSPEC_DATABASE_KEY", out)
        self.assertIsNone(self.read("v1/manifest.json"))

    def test_the_key_command_prints_only_the_public_half(self):
        code, out = self.run_cli(["database", "key"], {"ONSPEC_DATABASE_KEY": SECRET.hex()})
        self.assertEqual((code, out.strip()), (0, PUBLIC.hex()))

    def test_fetching_says_so_when_the_database_is_turned_off(self):
        code, out = self.run_cli(["database", "fetch"], {"XDG_STATE_HOME": self.cache, "ONSPEC_DATABASE": "off"})
        self.assertEqual(code, 1)
        self.assertIn("turned off", out)

    def test_the_pinned_key_and_address_are_well_formed(self):
        self.assertEqual(len(bytes.fromhex(database.DATABASE_KEY)), 32)
        database.http_get(database.DATABASE_URL, "1.0.0", manifest_base=database.DATABASE_MANIFEST_URL)

    def test_a_check_uses_the_cached_database_and_reports_its_version(self):
        from unittest import mock
        from onspec.cli import PROFILES_DIR, current_profiles, database_version
        self.put("gpu/pci/10de/2204.toml", CHIP.replace("Chip", "Chip from the database"))
        self.build()
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.cache, "ONSPEC_DATABASE": "on"}):
            self.assertIsNone(database_version())
            database.fetch(["gpu:pci:10de:2204"], database.cache_dir(), self.read, PUBLIC)
            ps = current_profiles(PROFILES_DIR)
            self.assertEqual(database_version(), "2026.12.23.1")
        gpu = Gpu(bus_id="0", vendor_id="10de", device_id="2204")
        self.assertEqual(ps.for_gpu(gpu).name, "Chip from the database")
        self.assertIsNotNone(ps.for_usb("291a:8392"))      # the plugin's own profile for the dock

    def test_turned_off_a_database_fetched_earlier_is_not_used_either(self):
        # ONSPEC_DATABASE=off keeps OnSpec to the profiles it came with, whatever is already cached.
        from unittest import mock
        from onspec import cli
        self.put("gpu/pci/10de/2204.toml", CHIP.replace("Chip", "Chip from the database"))
        self.build()
        gpu = Gpu(bus_id="0", vendor_id="10de", device_id="2204")
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.cache, "ONSPEC_DATABASE": "on"}):
            database.fetch(["gpu:pci:10de:2204"], database.cache_dir(), self.read, PUBLIC)
            self.assertEqual(cli.current_profiles(cli.PROFILES_DIR).for_gpu(gpu).name, "Chip from the database")
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.cache, "ONSPEC_DATABASE": "off"}):
            self.assertEqual(cli.current_profiles(cli.PROFILES_DIR).for_gpu(gpu).name, "NVIDIA GeForce RTX 3090")
            self.assertIsNone(cli.database_version())
            self.assertFalse(cli.database_expired())

    def test_a_saved_snapshot_is_judged_without_this_computers_database(self):
        from unittest import mock
        from onspec.cli import PROFILES_DIR, current_profiles
        self.put("gpu/pci/10de/2204.toml", CHIP.replace("Chip", "Chip from the database"))
        self.build()
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.cache}):
            database.fetch(["gpu:pci:10de:2204"], database.cache_dir(), self.read, PUBLIC)
            ps = current_profiles(PROFILES_DIR, live=False)
        self.assertNotEqual(ps.for_gpu(Gpu(bus_id="0", vendor_id="10de", device_id="2204")).name,
                            "Chip from the database")


class ReviewTests(Case):
    """What an independent review of this code found."""
    def test_a_bare_name_for_any_id_of_a_rated_profile_never_replaces_it(self):
        os.remove(os.path.join(self.src, "gpu/pci/10de/2204.toml"))   # the database doesn't have the chip
        self.build(names={"gpu:pci:10de:2205": "Just a name"})       # the starter chip's second id
        self.fetch(["gpu:pci:10de:2205"])
        starter = os.path.join(self.tmp.name, "starter")
        os.makedirs(os.path.join(starter, "gpu/pci/10de"))
        with open(os.path.join(starter, "gpu/pci/10de/2204.toml"), "w") as f:
            f.write(CHIP)
        ps = ProfileSet(database.merged(load_profiles(starter), starter, self.cache))
        self.assertEqual(ps.for_gpu(Gpu(bus_id="0", vendor_id="10de", device_id="2205")).name, "Chip")

    def test_a_server_that_answers_nonsense_is_just_unreachable(self):
        import http.client

        def opener(request, timeout):
            raise http.client.BadStatusLine("nonsense")
        self.assertIsNone(database.http_get("https://db.example/", "1.0.0", opener)("v1/manifest.json"))

    def test_all_the_requests_of_one_fetch_share_a_few_seconds(self):
        clock = [0.0]

        def opener(request, timeout):
            clock[0] += timeout
            raise OSError("slow")
        get = database.http_get("https://db.example/", "1.0.0", opener, clock=lambda: clock[0])
        for _ in range(50):
            get("v1/manifest.json")
        self.assertLessEqual(clock[0], database.BUDGET_SECONDS + database.TIMEOUT_SECONDS)

    def test_only_one_of_two_checks_starting_together_is_the_first_run(self):
        os.makedirs(self.cache)
        self.assertEqual([database.first_run(self.cache), database.first_run(self.cache)], [True, False])

    def test_a_fetch_leaves_another_fetchs_unfinished_file_alone(self):
        self.build()
        os.makedirs(os.path.join(self.cache, "shards"))
        other = os.path.join(self.cache, "shards", "tmpabc123")
        open(other, "w").close()
        self.fetch(["gpu:pci:10de:2204"])
        self.assertTrue(os.path.exists(other))

    def test_a_version_is_four_plain_numbers(self):
        for bad in ("2026.12.23.+1", "2026.12.23. 1", "2026.12.2_3.1", "2026.12.23", "a.b.c.d"):
            with self.assertRaises(ValueError):
                self.build(version=bad)

    def test_a_cache_that_cannot_be_written_never_breaks_the_check(self):
        from unittest import mock
        from onspec import cli
        with mock.patch.object(database, "published", lambda: True), \
                mock.patch.object(database, "first_run", lambda cache: True), \
                mock.patch.object(cli, "refresh_database", mock.Mock(side_effect=PermissionError("read-only"))), \
                mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.cache}):
            import contextlib
            import io
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli.main(["check", "--json", "--record"]), 0)
        self.assertIn("results", json.loads(out.getvalue()))

    def test_a_redirect_is_never_followed(self):
        self.assertIsNone(database.NoRedirect().redirect_request(None, None, 302, "Found", {}, "http://elsewhere/"))


class RefreshTests(Case):
    """When a plugin goes online for the database: once on its first check, and with Update."""
    def published(self):
        from unittest import mock
        self.build()
        self.asked = []
        stack = [mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.cache, "ONSPEC_DATABASE": "on"}),
                 mock.patch.object(database, "DATABASE_URL", "https://db.example/"),
                 mock.patch.object(database, "DATABASE_KEY", PUBLIC.hex()),
                 mock.patch.object(database, "http_get",
                                   lambda base, v, **kw: lambda rel: self.asked.append(rel) or self.read(rel))]
        for patch in stack:
            patch.start()
            self.addCleanup(patch.stop)

    def check(self, *more):
        import contextlib
        import io
        from onspec.cli import main
        from tests import REPO
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = main(["check", "--json", *more])
        return code, out.getvalue()

    def test_the_first_check_fetches_the_database_and_uses_it_at_once(self):
        self.published()
        code, out = self.check("--record")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["database"], "2026.12.23.1")
        self.assertEqual(self.asked[0], "v1/manifest.json")

    def test_later_checks_do_not_go_online_for_it(self):
        self.published()
        self.check("--record")
        del self.asked[:]
        self.check("--record")
        self.assertEqual(self.asked, [])

    def test_a_first_check_that_cannot_reach_it_carries_on_and_does_not_retry_every_check(self):
        self.published()
        self.read = lambda rel: None
        code, out = self.check("--record")
        self.assertEqual((code, json.loads(out)["database"]), (0, None))
        del self.asked[:]
        self.check("--record")
        self.assertEqual(self.asked, [])

    def test_a_check_in_a_terminal_never_goes_online(self):
        self.published()
        self.check()
        self.assertEqual(self.asked, [])

    def test_nothing_is_fetched_while_the_database_is_turned_off(self):
        from unittest import mock
        called = []
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.cache}), \
                mock.patch.object(database, "http_get", lambda *a: called.append(a)):
            self.check("--record")
        self.assertEqual(called, [])

    def test_update_refreshes_the_database_afterwards(self):
        from unittest import mock
        from onspec import cli
        self.published()
        self.check("--record")
        self.build(version="2026.12.24.1")
        ran = []
        with mock.patch("subprocess.run", lambda argv, **kw: ran.append(argv) or mock.Mock(returncode=0)):
            self.assertEqual(cli.main(["update"]), 0)
        self.assertEqual(ran[-1][-2:], ["database", "fetch"])


class HttpTests(unittest.TestCase):
    def test_a_path_is_asked_for_under_the_databases_address_and_nowhere_else(self):
        seen = []

        def opener(request, timeout):
            seen.append((request.full_url, request.get_header("User-agent")))
            raise OSError("offline")
        get = database.http_get("https://db.example/onspec/", "1.0.0", opener)
        self.assertIsNone(get("v1/manifest.json"))
        self.assertEqual(seen, [("https://db.example/onspec/v1/manifest.json", "onspec/1.0.0")])
        for bad in ("../secret", "v1/../../x", "http://elsewhere/x", "/etc/passwd", "v1/shards/a b.json"):
            self.assertIsNone(get(bad))
        self.assertEqual(len(seen), 1)

    def test_the_manifest_can_come_from_its_own_address_and_shards_from_the_host(self):
        seen = []

        def opener(request, timeout):
            seen.append(request.full_url)
            raise OSError("offline")
        get = database.http_get("https://db.example/", "1.0.0", opener, manifest_base="https://relay.example")
        for path in ("v1/manifest.json", "v1/manifest.json.sig", "v1/shards/abc.json"):
            get(path)
        self.assertEqual(seen, ["https://relay.example/v1/manifest.json", "https://relay.example/v1/manifest.json.sig",
                                "https://db.example/v1/shards/abc.json"])
        with self.assertRaises(ValueError):
            database.http_get("https://db.example/", "1.0.0", manifest_base="http://relay.example")

    def test_only_https_addresses_are_used(self):
        with self.assertRaises(ValueError):
            database.http_get("http://db.example/", "1.0.0")


class MergeTests(Case):
    def test_the_database_wins_over_the_starter_set_for_the_same_part(self):
        self.build()
        self.fetch(["gpu:pci:10de:2204", "device:usb:291a:8392"])
        starter = os.path.join(self.tmp.name, "starter")
        os.makedirs(os.path.join(starter, "gpu/pci/10de"))
        with open(os.path.join(starter, "gpu/pci/10de/2204.toml"), "w") as f:
            f.write(CHIP.replace("93", "90"))
        os.makedirs(os.path.join(starter, "gpu/pci/8086"))
        with open(os.path.join(starter, "gpu/pci/8086/a721.toml"), "w") as f:
            f.write(CHIP.replace("10de:2204", "8086:a721").replace(', "10de:2205"', ""))
        merged = database.merged(load_profiles(starter), starter, self.cache)
        ps = ProfileSet(merged)
        self.assertEqual(ps.for_gpu(Gpu(bus_id="0", vendor_id="10de", device_id="2204")).facts["tjmax_c"].value, 93)
        self.assertIsNotNone(ps.for_gpu(Gpu(bus_id="0", vendor_id="8086", device_id="a721")))
        self.assertEqual(len(merged), 3)

    def test_a_bare_name_from_the_database_never_replaces_a_profile_with_ratings(self):
        self.build(names={"gpu:pci:8086:a721": "Just a name"})
        self.fetch(["gpu:pci:8086:a721"])
        starter = os.path.join(self.tmp.name, "starter")
        os.makedirs(os.path.join(starter, "gpu/pci/8086"))
        with open(os.path.join(starter, "gpu/pci/8086/a721.toml"), "w") as f:
            f.write(CHIP.replace("10de:2204", "8086:a721").replace(', "10de:2205"', ""))
        [only] = database.merged(load_profiles(starter), starter, self.cache)
        self.assertEqual((only.name, only.facts["tjmax_c"].value), ("Chip", 93))


class AskedTests(unittest.TestCase):
    def test_a_profile_set_remembers_the_keys_it_was_asked_for(self):
        ps = ProfileSet([])
        ps.for_gpu(Gpu(bus_id="0", vendor_id="10DE", device_id="2204"))
        ps.for_usb("291A:8392")
        self.assertEqual(ps.asked, {"gpu:pci:10de:2204", "device:usb:291a:8392"})


if __name__ == "__main__":
    unittest.main()


class DailyRefreshTests(Case):
    """The panel's update check (every 6 hours, already online) also refreshes the database, at
    most once a day: a newly published profile, or a newly attached part's, arrives by itself."""
    T = 1_800_000_000

    def test_a_refresh_is_due_once_a_day(self):
        self.assertTrue(database.due(self.cache, now=self.T))
        self.assertFalse(database.due(self.cache, now=self.T + 3600))
        self.assertTrue(database.due(self.cache, now=self.T + 86400))
        self.assertFalse(database.due(self.cache, now=self.T + 86401))

    def test_a_clock_set_back_does_not_put_the_next_refresh_off_forever(self):
        self.assertTrue(database.due(self.cache, now=self.T))
        self.assertTrue(database.due(self.cache, now=self.T - 10 * 86400))

    def test_a_cache_that_cannot_be_written_is_never_due(self):
        with open(self.cache, "w"):        # a file where the folder should be
            pass
        self.assertFalse(database.due(self.cache, now=self.T))

    def check(self, refresh, due=True, published=True, status=None):
        import contextlib
        import io
        from unittest import mock
        from onspec import cli
        out = io.StringIO()
        status = status or {"available": False, "behind": 0, "changes": [], "error": ""}
        with mock.patch.object(database, "published", lambda: published), \
                mock.patch.object(database, "due", lambda cache: due), \
                mock.patch.object(cli, "refresh_database", refresh), \
                mock.patch("onspec.update.update_status", return_value=dict(status)), \
                mock.patch("onspec.newest.collect", return_value=None), \
                mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.tmp.name}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["update", "--check"]), 0)
        return json.loads(out.getvalue())

    def fetched(self, version):
        from unittest import mock
        def refresh(probe):
            folder = os.path.join(self.tmp.name, "onspec", "database")
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, "state.json"), "w") as f:
                json.dump({"version": version, "shards": {}}, f)
            return version
        return mock.Mock(side_effect=refresh)

    def test_the_update_check_refreshes_the_database_and_says_when_it_changed(self):
        refresh = self.fetched("2026.12.24.1")
        self.assertTrue(self.check(refresh)["newer_versions"])
        self.assertEqual(refresh.call_count, 1)
        self.assertFalse(self.check(self.fetched("2026.12.24.1"))["newer_versions"])     # the same again

    def test_no_refresh_when_one_is_not_due_or_the_database_is_turned_off(self):
        for due, published in ((False, True), (True, False)):
            refresh = self.fetched("2026.12.24.1")
            self.assertFalse(self.check(refresh, due=due, published=published)["newer_versions"])
            self.assertEqual(refresh.call_count, 0)

    def test_a_refresh_that_fails_never_costs_the_panel_its_answer(self):
        from unittest import mock
        for error in (database.Refused("not signed"), OSError("offline"), RuntimeError("anything")):
            got = self.check(mock.Mock(side_effect=error), status={"available": True, "behind": 2, "changes": [], "error": ""})
            self.assertTrue(got["available"])


class SmallDatabaseTests(Case):
    """While the database has few shards, a shard holds about one part, so asking for a shard would
    tell the host which part this computer has. Until then all of it is fetched."""
    def setUp(self):
        super().setUp()
        from unittest import mock
        whole = mock.patch.object(database, "WHOLE_SHARDS", 256)
        whole.start()
        self.addCleanup(whole.stop)

    def shards(self):
        return sorted(json.loads(self.read("v1/manifest.json"))["shards"])

    def test_all_of_a_small_database_is_fetched_whatever_this_computer_has(self):
        self.build()
        for keys in (["gpu:pci:10de:2204"], ["storage:model:nobody has this"], []):
            asked = []
            shutil.rmtree(self.cache, ignore_errors=True)
            self.fetch(keys, get=lambda rel: asked.append(rel) or self.read(rel))
            self.assertEqual(sorted(asked[2:]), [f"v1/shards/{name}.json" for name in self.shards()], keys)

    def test_a_database_with_more_shards_than_that_is_fetched_by_part(self):
        self.build()
        from unittest import mock
        with mock.patch.object(database, "WHOLE_SHARDS", len(self.shards()) - 1):
            asked = []
            self.fetch(["gpu:pci:10de:2204"], get=lambda rel: asked.append(rel) or self.read(rel))
        self.assertEqual(asked[2:], [f"v1/shards/{index.shard('gpu:pci:10de:2204')}.json"])

    def test_shards_are_fetched_several_at_a_time(self):
        import threading
        self.build()
        self.assertGreaterEqual(len(self.shards()), 2)
        together, first_two = threading.Barrier(2, timeout=5), threading.Semaphore(2)

        def get(rel):
            if "/shards/" in rel and first_two.acquire(blocking=False):
                together.wait()         # passes only when two shards are being asked for at once
            return self.read(rel)
        self.assertEqual(self.fetch([], get=get), "2026.12.23.1")
        self.assertEqual(len(database.load(self.cache)), 2)

    def test_the_limit_is_small_enough_to_fetch_within_the_time_a_check_allows(self):
        # About 0.2 seconds a shard, measured: all of them, FETCHERS at a time, in a third of the budget.
        self.assertLessEqual(database.WHOLE_SHARDS * 0.2 / database.FETCHERS, database.BUDGET_SECONDS / 3)

    def test_after_one_shard_fails_the_rest_are_not_asked_for(self):
        from unittest import mock
        for n in range(40):
            self.put(f"device/usb/1234/{n:04x}.toml", DOCK.replace("291a:8392", f"1234:{n:04x}"))
        self.build()
        asked = []

        def get(rel):
            asked.append(rel)
            return None if "/shards/" in rel else self.read(rel)
        with mock.patch.object(database, "FETCHERS", 1), self.assertRaises(database.Refused):
            self.fetch([], get=get)
        self.assertEqual(len(asked), 3)          # the manifest, its signature, one shard
        self.assertIsNone(database.version(self.cache))


class ExpiryTests(Case):
    """A manifest says until when it is good. Without that, a host serving an old, validly signed
    copy for ever would look the same as a database with nothing new."""
    import datetime as _dt
    DAY = _dt.date(2026, 12, 23)

    def build(self, expires="2027-01-27", **kw):
        return database.build(self.src, self.out, kw.pop("version", "2026.12.23.1"), SECRET, expires=expires, **kw)

    def fetch(self, today):
        return database.fetch(["gpu:pci:10de:2204"], self.cache, self.read, PUBLIC, today=today)

    def test_the_manifest_carries_its_last_good_day_under_the_signature(self):
        self.assertEqual(self.build()["expires"], "2027-01-27")
        self.assertEqual(json.loads(self.read("v1/manifest.json"))["expires"], "2027-01-27")

    def test_a_database_is_taken_through_its_last_good_day_and_refused_after(self):
        self.build()
        self.assertEqual(self.fetch(self._dt.date(2027, 1, 27)), "2026.12.23.1")
        shutil.rmtree(self.cache)
        with self.assertRaisesRegex(database.Refused, "expired"):
            self.fetch(self._dt.date(2027, 1, 28))
        self.assertIsNone(database.version(self.cache))

    def test_a_database_is_not_built_without_a_real_last_good_day(self):
        for bad in ("soon", "2027-13-01", 20270127, "", None):
            with self.assertRaises(ValueError, msg=bad):
                self.build(expires=bad)

    def test_a_signed_manifest_whose_last_good_day_is_not_a_date_is_refused(self):
        for bad in ("soon", "2027-13-01", 20270127, "", None):
            self.build()
            self.sign_again(lambda m: m.update(expires=bad))
            with self.assertRaisesRegex(database.Refused, "not one this OnSpec reads", msg=bad):
                self.fetch(self.DAY)

    def test_a_signed_manifest_that_names_no_last_good_day_is_refused(self):
        # Every database signed before they carried one: no host can serve those again.
        self.build()
        self.sign_again(lambda m: m.pop("expires"))
        with self.assertRaisesRegex(database.Refused, "not one this OnSpec reads"):
            self.fetch(self.DAY)
        self.assertIsNone(database.version(self.cache))

    def test_what_is_cached_is_kept_and_known_to_be_out_of_date_once_its_day_passes(self):
        self.build()
        self.fetch(self.DAY)
        self.assertFalse(database.expired(self.cache, today=self._dt.date(2027, 1, 27)))
        self.assertTrue(database.expired(self.cache, today=self._dt.date(2027, 1, 28)))
        self.assertEqual(len(database.load(self.cache)), 1)       # still used: better than nothing

    def test_nothing_cached_or_a_cache_from_before_days_were_named_is_not_out_of_date(self):
        self.assertFalse(database.expired(self.cache, today=self.DAY))
        os.makedirs(self.cache)
        for state in ({"version": "2026.12.23.1", "shards": {}}, {"version": "2026.12.23.1", "shards": {}, "expires": 7}):
            with open(os.path.join(self.cache, "state.json"), "w") as f:      # as an older OnSpec left it
                json.dump(state, f)
            self.assertFalse(database.expired(self.cache, today=self._dt.date(2040, 1, 1)))

    def test_a_check_reports_a_database_past_its_day(self):
        import contextlib
        import io
        from unittest import mock
        from onspec import cli
        self.build(expires="2026-12-22")
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.cache, "ONSPEC_DATABASE": "on"}):
            database.fetch([], database.cache_dir(), self.read, PUBLIC, today=self._dt.date(2026, 12, 22))
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli.main(["check", "--json"]), 0)
            report = json.loads(out.getvalue())
            self.assertEqual((report["database"], report["database_expired"]), ("2026.12.23.1", True))
        fixture = os.path.join(os.path.dirname(__file__), "fixtures")
        self.assertTrue(os.path.isdir(fixture))

    def test_the_build_command_takes_the_last_good_day(self):
        import contextlib
        import io
        from unittest import mock
        from onspec import cli
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"ONSPEC_DATABASE_KEY": SECRET.hex()}), contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["database", "build", self.src, "--out", self.out, "--version", "2026.12.23.1",
                                       "--expires", "2027-01-27"]), 0)
        self.assertEqual(json.loads(self.read("v1/manifest.json"))["expires"], "2027-01-27")
        with mock.patch.dict(os.environ, {"ONSPEC_DATABASE_KEY": SECRET.hex()}), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["database", "build", self.src, "--out", self.out, "--version", "2026.12.23.1",
                                       "--expires", "soon"]), 1)
