# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The compiled profile database. Building it turns a folder of profiles (and name-only parts)
into shards by hashed key, with a manifest of every shard's SHA-256, signed. Fetching it takes the
manifest, checks the signature, and downloads only the shards this computer's parts hash into, so
the server learns a bucket of parts and never the part. What comes back is data, never code: each
profile is read by this OnSpec's own validator before it is used.

    v1/manifest.json        {"schema": 1, "version": "2026.12.23.1", "shards": {"a3f": "<sha256>"}}
    v1/manifest.json.sig    the manifest's Ed25519 signature, in hex
    v1/shards/a3f.json      {"profiles": {"gpu/pci/8086/a721.toml": "<its TOML>"}, "names": "<records>"}
"""
import concurrent.futures
import datetime
import hashlib
import http.client
import json
import os
import re
import shutil
import tempfile
import threading
import time
import tomllib
import unicodedata
import urllib.request

from onspec import ed25519, index
from onspec.profiles import _files, _profile_errors, from_data, validate_profiles
from onspec.state import state_dir

# Where the published database is, and the key its manifest must be signed with.
DATABASE_URL = "https://onspec-database.gigeconomystudio.workers.dev"
DATABASE_KEY = "8a6cc6da3d24c416605269546ec320e34b778d82ec8bbe63d941392d49377f7d"
# Where the manifest and its signature are asked for, when not DATABASE_URL: OnSpec's relay, which
# passes them on and logs the request (the sender's address, the time, this OnSpec's version).
DATABASE_MANIFEST_URL = "https://onspec-submit.gigeconomystudio.workers.dev"
PATH = re.compile(r"v\d+/(manifest\.json(\.sig)?|shards/[0-9a-f]{1,8}\.json)")

SCHEMA = 1
ROOT = f"v{SCHEMA}"
MAX_MANIFEST = 2_000_000      # bytes: 4,096 shards need about 300,000
MAX_SHARD = 8_000_000


class Refused(Exception):
    """The database on offer can't be used; whatever is cached stays."""


def _number(version):
    """"2026.12.23.1" as numbers, so versions order; None when it isn't four plain numbers."""
    if not isinstance(version, str) or not re.fullmatch(r"\d{1,6}(\.\d{1,6}){3}", version):
        return None
    return tuple(int(p) for p in version.split("."))


def _dump(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def _day(text):
    """A "2027-01-27" as a date, or None."""
    try:
        return datetime.date.fromisoformat(text) if isinstance(text, str) and len(text) == 10 else None
    except ValueError:
        return None


def _today():
    return datetime.datetime.now(datetime.timezone.utc).date()


def build(profiles_dir, out_dir, version, secret, names=None, *, expires):
    """Write the database for profiles_dir under out_dir; the manifest. expires: its last good
    day, "2027-01-27", after which no OnSpec takes it. Raises ValueError, and writes nothing, when
    a profile is broken or not at the path its id gives it."""
    if _number(version) is None:
        raise ValueError(f"not a database version (year.month.day.serial): {version!r}")
    if _day(expires) is None:
        raise ValueError(f"not a day (year-month-day): {expires!r}")
    errors = validate_profiles(profiles_dir, placed=True)
    if errors:
        raise ValueError("\n".join(errors))
    shards = {}
    for path in _files(profiles_dir):
        rel = os.path.relpath(path, profiles_dir).replace(os.sep, "/")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        data = tomllib.loads(text)
        for key in index.keys(data["kind"], data["match"]) or ():
            shards.setdefault(index.shard(key), {"profiles": {}, "names": {}})["profiles"][rel] = text
    for key, name in (names or {}).items():
        shards.setdefault(index.shard(key), {"profiles": {}, "names": {}})["names"][key] = name
    files = {name: _dump({"profiles": s["profiles"], "names": index.write_records(s["names"])})
             for name, s in shards.items()}
    manifest = {"schema": SCHEMA, "version": version,
                "shards": {name: hashlib.sha256(raw).hexdigest() for name, raw in files.items()},
                "expires": expires}
    raw_manifest = _dump(manifest)
    root = os.path.join(out_dir, ROOT)
    shutil.rmtree(root, ignore_errors=True)
    os.makedirs(os.path.join(root, "shards"))
    for name, raw in files.items():
        with open(os.path.join(root, "shards", f"{name}.json"), "wb") as f:
            f.write(raw)
    with open(os.path.join(root, "manifest.json.sig"), "w") as f:
        f.write(ed25519.sign(secret, raw_manifest).hex())
    with open(os.path.join(root, "manifest.json"), "wb") as f:
        f.write(raw_manifest)
    return manifest


def cache_dir():
    """Where this computer keeps the shards it fetched."""
    return str(state_dir() / "database")


def published():
    """Is there a database to fetch? Not with ONSPEC_DATABASE=off in the environment, which keeps
    OnSpec to the profiles it came with."""
    return bool(DATABASE_URL and DATABASE_KEY) and os.environ.get("ONSPEC_DATABASE") != "off"


def first_run(cache):
    """Has this computer never tried to fetch the database? True once: the try is noted, so a
    check that couldn't reach it doesn't go online again (Update does)."""
    if version(cache) is not None:
        return False
    os.makedirs(cache, exist_ok=True)
    try:        # made in one step, so of two checks starting together only one is the first
        os.close(os.open(os.path.join(cache, "tried"), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    except OSError:
        return False
    return True


# While the database has this many shards or fewer, a shard holds about one part, and asking for
# one would tell the host which part this computer has: all of it is fetched. A shard takes about
# a fifth of a second, so this many, FETCHERS at a time, fit the time a fetch is allowed
# (BUDGET_SECONDS). Past it a shard still holds few parts: the host learns less as the database
# grows, not nothing.
WHOLE_SHARDS = 256
FETCHERS = 16               # shards asked for at a time
REFRESH_SECONDS = 24 * 3600


def due(cache, now=None):
    """Is it a day since this computer last asked for the database? Saying yes notes the asking,
    so of several update checks in a day (one per monitor's bar, every 6 hours) one refreshes.
    A cache that can't be written is never due."""
    now = time.time() if now is None else now
    marker = os.path.join(cache, "asked")
    try:
        os.makedirs(cache, exist_ok=True)
        try:
            if 0 <= now - os.stat(marker).st_mtime < REFRESH_SECONDS:
                return False
        except FileNotFoundError:
            pass
        with open(marker, "a"):
            pass
        os.utime(marker, (now, now))
        return True
    except OSError:
        return False


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """The database's files are where OnSpec says they are: a redirect (which could leave https) is
    an answer OnSpec doesn't take."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


TIMEOUT_SECONDS = 5       # one request
BUDGET_SECONDS = 12       # every request of one fetch together: a check is stopped at 45 seconds


def http_get(base, onspec_version, opener=None, manifest_base=None, clock=time.monotonic):
    """get(path) for fetch: the database's files over HTTPS, and only its files. The request says
    which OnSpec is asking and nothing about this computer. manifest_base: where the manifest and
    its signature come from instead (shards always come from base). Every failure is None; so is
    every request after BUDGET_SECONDS."""
    if not base.startswith("https://") or not (manifest_base or base).startswith("https://"):
        raise ValueError("the database's address must be https")
    base = base.rstrip("/") + "/"
    manifest_base = (manifest_base or base).rstrip("/") + "/"
    opener = opener or urllib.request.build_opener(NoRedirect).open
    start = clock()

    def get(path):
        if not PATH.fullmatch(path) or clock() - start > BUDGET_SECONDS:
            return None
        request = urllib.request.Request((manifest_base if "manifest" in path else base) + path,
                                         headers={"User-Agent": f"onspec/{onspec_version}"})
        try:
            with opener(request, timeout=TIMEOUT_SECONDS) as response:
                return response.read(MAX_SHARD + 1)
        except (OSError, ValueError, http.client.HTTPException):
            return None
    return get


def _state(cache_dir):
    try:
        with open(os.path.join(cache_dir, "state.json")) as f:
            state = json.load(f)
        return state if isinstance(state, dict) and isinstance(state.get("shards"), dict) else {}
    except (OSError, ValueError):
        return {}


def version(cache_dir):
    """The cached database's version, or None when nothing is cached."""
    return _state(cache_dir).get("version")


def cached(cache_dir):
    """What is cached: the version and each shard's digest. Equal before and after a fetch that
    brought nothing new."""
    return _state(cache_dir)


def _manifest(get, public, today=None):
    raw, sig = get(f"{ROOT}/manifest.json"), get(f"{ROOT}/manifest.json.sig")
    if raw is None or sig is None:
        raise Refused("the database could not be reached")
    try:
        signature = bytes.fromhex(sig.decode().strip())
    except (UnicodeDecodeError, ValueError):
        raise Refused("the manifest's signature is not readable") from None
    if len(raw) > MAX_MANIFEST or not ed25519.verify(public, raw, signature):
        raise Refused("the manifest is not signed by OnSpec's database key")
    try:
        manifest = json.loads(raw)
    except ValueError:
        raise Refused("the manifest is not readable") from None
    shards = manifest.get("shards") if isinstance(manifest, dict) else None
    if (not isinstance(shards, dict) or manifest.get("schema") != SCHEMA or _number(manifest.get("version")) is None
            or not all(isinstance(k, str) and isinstance(v, str) for k, v in shards.items())):
        raise Refused("the manifest is not one this OnSpec reads")
    # Its last good day, signed with the rest: a host can't serve an old database for ever. Every
    # manifest must name one, so none signed before they did can be served again either.
    last = _day(manifest.get("expires"))
    if last is None:
        raise Refused("the manifest is not one this OnSpec reads")
    if (today or _today()) > last:
        raise Refused("the database on offer has expired")
    return manifest


def expired(cache_dir, today=None):
    """Is the cached database past its last good day? It is still used: old facts beat none.
    False when nothing is cached or it names no day."""
    last = _day(_state(cache_dir).get("expires"))
    return last is not None and (today or _today()) > last


def fetch(keys, cache_dir, get, public, today=None):
    """Bring cache_dir up to date for the parts with these keys; the database's version.
    get(path) answers a path's bytes, or None. Raises Refused, leaving the cache as it was, when the
    manifest isn't signed by public, a shard isn't what the manifest says, the database is older
    than the cached one, or it can't be reached."""
    manifest = _manifest(get, public, today)
    state = _state(cache_dir)
    if _number(state.get("version")) and _number(manifest["version"]) < _number(state["version"]):
        raise Refused("the database on offer is older than the one already here")
    if len(manifest["shards"]) <= WHOLE_SHARDS:
        wanted = sorted(manifest["shards"])     # all of a small database: which parts are here stays here
    else:
        wanted = sorted({index.shard(k) for k in keys} & set(manifest["shards"]))
    need = [name for name in wanted
            if not (state and state["shards"].get(name) == manifest["shards"][name]
                    and os.path.exists(os.path.join(cache_dir, "shards", f"{name}.json")))]
    stop = threading.Event()        # one shard failed: the rest aren't asked for

    def shard(name):
        """A shard's bytes once they are what the manifest says; else why not."""
        if stop.is_set():
            return None
        raw = get(f"{ROOT}/shards/{name}.json")
        if raw is None:
            problem = f"shard {name} could not be reached"
        elif len(raw) > MAX_SHARD or hashlib.sha256(raw).hexdigest() != manifest["shards"][name]:
            problem = f"shard {name} is not what the manifest says"
        else:
            return raw
        stop.set()
        return Refused(problem)
    with concurrent.futures.ThreadPoolExecutor(max_workers=FETCHERS) as pool:
        answers = list(pool.map(shard, need))
    for answer in answers:
        if isinstance(answer, Refused):
            raise answer
    if stop.is_set():
        raise Refused("the database could not be fetched")
    fresh = dict(zip(need, answers))
    folder = os.path.join(cache_dir, "shards")
    os.makedirs(folder, exist_ok=True)
    for name, raw in fresh.items():
        _replace(os.path.join(folder, f"{name}.json"), raw)
    for stale in set(os.listdir(folder)) - {f"{name}.json" for name in wanted}:
        if stale.endswith(".json"):       # not another fetch's unfinished file
            os.remove(os.path.join(folder, stale))
    _replace(os.path.join(cache_dir, "state.json"),
             _dump({"version": manifest["version"], "shards": {n: manifest["shards"][n] for n in wanted},
                    **({"expires": manifest["expires"]} if "expires" in manifest else {})}))
    return manifest["version"]


def _replace(path, raw):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path))
    with os.fdopen(fd, "wb") as f:
        f.write(raw)
    os.replace(tmp, path)


def _shards(cache_dir):
    """Each cached shard the state file lists, as data. A shard that isn't readable is skipped."""
    for name in sorted(_state(cache_dir).get("shards", {})):
        try:
            with open(os.path.join(cache_dir, "shards", f"{name}.json"), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            yield data


def load(cache_dir, root=""):
    """The cached database's profiles, each at root/<its path>, then its name-only parts as
    profiles that just name them. A profile this OnSpec's validator finds a mistake in is left out,
    as a broken file in profiles/ is."""
    found = {}
    for data in _shards(cache_dir):
        profiles = data.get("profiles")
        for rel, text in sorted(profiles.items()) if isinstance(profiles, dict) else ():
            try:
                parsed = tomllib.loads(text)
                if rel in found or _profile_errors(rel, parsed) \
                        or index.profile_path(parsed["kind"], parsed["match"]) != rel:
                    continue
                found[rel] = from_data(os.path.join(root, *rel.split("/")), parsed)
            except (tomllib.TOMLDecodeError, TypeError, ValueError, AttributeError, KeyError):
                continue
    for key, name in sorted(names(cache_dir).items()):       # a part that only has a name
        part = index.match_from_key(key)
        rel = part and index.profile_path(*part)
        if rel and rel not in found and _plain(name) and not _profile_errors(rel, {"schema": SCHEMA, "kind": part[0],
                                                                  "name": name, "match": part[1]}):
            found[rel] = from_data(os.path.join(root, *rel.split("/")),
                                   {"kind": part[0], "name": name, "match": part[1]})
    return [found[rel] for rel in sorted(found)]


def _plain(name):
    """A name-only part's name is shown without a person having read it: plain printable text only."""
    return 0 < len(name) <= 120 and name.isprintable() and not set(name) & set("<>") \
        and not any(unicodedata.category(c) in ("Cf", "Co", "Cs") for c in name)


def names(cache_dir):
    """{key: name} for the name-only parts in the cached shards."""
    out = {}
    for data in _shards(cache_dir):
        if isinstance(data.get("names"), str):
            out.update(index.read_records(data["names"]))
    return out


def merged(starter, starter_dir, cache_dir):
    """The cached database's profiles, then the plugin's own (its starter set) for every part the
    cache has nothing on. The database is the newer of the two."""
    own = {key for p in starter for key in index.keys(p.kind, p.match) or ()}
    bare = lambda p: not (p.facts or p.fixes or p.checklist or p.bios)
    # A bare name never replaces a profile the plugin has for any id of the same part.
    cached = [p for p in load(cache_dir, starter_dir)
              if not (bare(p) and own & set(index.keys(p.kind, p.match) or ()))]
    have = {os.path.realpath(p.path) for p in cached}
    return cached + [p for p in starter if os.path.realpath(p.path) not in have]
