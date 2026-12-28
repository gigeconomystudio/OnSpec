# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Hardware profiles: what each part is rated for, and where that claim
comes from. One TOML file per part under profiles/<kind>/."""
import datetime
import re
import os
import tomllib
from dataclasses import dataclass, field

from onspec import index

KINDS = ("cpu", "board", "memory", "gpu", "display", "storage", "network", "device")
STATUSES = ("claimed", "confirmed", "observed")
CONFIRMATIONS_NEEDED = 3

MATCH_KEYS = {
    "cpu": {"vendor", "family", "models"},
    # types: a maker's machine types, the first four characters of the model number its firmware reports
    # ("21CC" of "21CCS8FQ00"): one profile for every configuration of a model
    # products: the product names its firmware reports, whole, where a maker has no machine types
    # ("Laptop 13 (AMD Ryzen 7040Series)")
    "board": {"vendor", "name", "types", "products"},
    "memory": {"part_number"},
    # maker: the PCI vendor ids a card maker's cards carry as their subsystem's: names the maker, no card
    "gpu": {"pci", "subsystem", "maker"},
    "display": {"edid"},
    "storage": {"model"},
    "network": {"pci", "usb", "thunderbolt", "subsystem"},   # subsystem: which module, on a chip several share
    # thunderbolt: a service over a Thunderbolt cable, as "<key>:<protocol id>", such as "network:1"
    "device": {"usb", "fwupd", "acpi"},
}
REQUIRED_MATCH = {
    "cpu": [{"vendor", "family", "models"}],
    "board": [{"vendor", "name"}, {"vendor", "types"}, {"vendor", "products"}],
    "memory": [{"part_number"}],
    "gpu": [{"pci"}, {"maker"}],
    "display": [{"edid"}],
    "storage": [{"model"}],
    "network": [{"pci"}, {"usb"}, {"thunderbolt"}],   # any one
    "device": [{"usb"}, {"fwupd"}, {"acpi"}],   # fwupd: model-level instance ids, for parts not on USB;
                                                # acpi: ACPI hardware ids, for parts neither fwupd nor a bus names
}
USB_RELEASE = "usb-release"      # installed_version_from: the USB release number (bcdDevice) is the firmware's
# installed_version_from: the four version bytes of MIDI's identity reply, as sent or last to first
MIDI_IDENTITY = ("midi-identity", "midi-identity-reversed")
# installed_version_from: bcdDevice's two bytes are the version's first two numbers in hex: 0112 is 1.18, of 1.18.42
USB_RELEASE_HEX = "usb-release-hex"
# installed_version_from: a Samsung monitor's own answer over DDC/CI (onspec/ddc.py)
SAMSUNG_DDC = "samsung-ddc"
READINGS = (USB_RELEASE, USB_RELEASE_HEX, SAMSUNG_DDC) + MIDI_IDENTITY


@dataclass
class Fact:
    key: str
    value: object
    status: str
    source: str
    confirmations: int = 0
    checked: datetime.date | None = None   # when someone last compared it with the maker
    label: str | None = None               # the maker's own name for the value, e.g. F3

    @property
    def usable(self):
        """May this fact decide a warn or fail? Observed facts need 3 confirmations."""
        if self.status in ("claimed", "confirmed"):
            return True
        return self.status == "observed" and self.confirmations >= CONFIRMATIONS_NEEDED


@dataclass
class Profile:
    path: str
    kind: str
    name: str
    match: dict
    facts: dict = field(default_factory=dict)
    fixes: dict = field(default_factory=dict)
    checklist: list = field(default_factory=list)
    bios: list = field(default_factory=list)

    def facts_for_bios(self, version):
        merged = dict(self.facts)
        for entry in self.bios:
            if version is not None and str(entry.get("version")) == str(version):
                merged.update(entry.get("facts", {}))
        return merged


def _facts(table):
    facts = {}
    for key, f in (table or {}).items():
        if isinstance(f, dict):
            facts[key] = Fact(key=key, value=f.get("value"), status=f.get("status", ""),
                              source=f.get("source", ""),
                              confirmations=int(f.get("confirmations", 0) or 0),
                              checked=f.get("checked"), label=f.get("label"))
    return facts


def _files(directory):
    for dirpath, dirnames, filenames in os.walk(directory):
        dirnames.sort()
        for name in sorted(filenames):
            if name.endswith(".toml"):
                yield os.path.join(dirpath, name)


def from_data(path, data):
    """A Profile from a parsed profile file."""
    bios = [{"version": b.get("version"), "facts": _facts(b.get("facts"))}
            for b in data.get("bios", []) if isinstance(b, dict)]
    return Profile(path=path, kind=data.get("kind", ""), name=data.get("name", ""),
                   match=data.get("match", {}) or {}, facts=_facts(data.get("facts")),
                   fixes=data.get("fixes", {}) or {}, checklist=data.get("checklist", []) or [],
                   bios=bios)


def _parse(path):
    with open(path, "rb") as f:
        return from_data(path, tomllib.load(f))


def load_profiles(directory):
    """Every valid profile in directory; invalid files are skipped (see validate_profiles)."""
    profiles = []
    for path in _files(directory):
        try:
            with open(path, "rb") as f:
                if _profile_errors(path, tomllib.load(f)):
                    continue      # a broken profile must never break the report
            profile = _parse(path)
        except (OSError, tomllib.TOMLDecodeError, TypeError, ValueError, AttributeError):
            continue
        profiles.append(profile)
    return profiles


def _is_url(text):
    return isinstance(text, str) and text.startswith(("http://", "https://"))


def _fact_errors(where, key, f):
    if not isinstance(f, dict):
        return [f"{where}: fact {key} is not a table"]
    errors = []
    status = f.get("status")
    if "value" not in f:
        errors.append(f"{where}: fact {key} has no value")
    if not f.get("source"):
        errors.append(f"{where}: fact {key} has no source")
    if status not in STATUSES:
        errors.append(f"{where}: fact {key} has bad status {status!r} (use {', '.join(STATUSES)})")
    elif status in ("claimed", "confirmed") and f.get("source") and not _is_url(f.get("source")):
        errors.append(f"{where}: fact {key} is {status} but its source is not a URL")
    checked = f.get("checked")
    if checked is None and key.startswith("latest_"):
        errors.append(f"{where}: fact {key} needs a checked date (checked = YYYY-MM-DD)")
    elif checked is not None and (type(checked) is not datetime.date):
        errors.append(f"{where}: fact {key} checked must be a date (checked = YYYY-MM-DD)")
    if key == "installed_version_from" and f.get("value") not in READINGS:
        errors.append(f'{where}: fact {key} must be ' + ", ".join(f'"{r}"' for r in READINGS))
    if "label" in f and not isinstance(f["label"], str):
        errors.append(f"{where}: fact {key} label must be text")
    if "watch" in f:
        errors += _watch_errors(where, key, f["watch"])
    return errors


def _watch_errors(where, key, w):
    """[facts.X.watch]: the maker's page the daily watch reads, and a pattern whose first group is the version."""
    if not isinstance(w, dict):
        return [f"{where}: fact {key} watch is not a table"]
    errors = []
    if not (isinstance(w.get("url"), str) and w["url"].startswith("https://")):
        errors.append(f"{where}: fact {key} watch needs an https url")
    try:
        if re.compile(w.get("pattern") if isinstance(w.get("pattern"), str) else "").groups < 1:
            errors.append(f"{where}: fact {key} watch pattern needs a (group) around the version")
    except re.error as e:
        errors.append(f"{where}: fact {key} watch pattern does not compile: {e}")
    unknown = set(w) - {"url", "pattern"}
    if unknown:
        errors.append(f"{where}: fact {key} watch has unknown keys {sorted(unknown)}")
    return errors


LIST_MATCH_KEYS = {"maker": str, "types": str, "products": str, "models": int, "part_number": str, "pci": str, "usb": str, "edid": str, "model": str,
                   "subsystem": str, "fwupd": str, "thunderbolt": str, "acpi": str}
TABLES = {"facts": dict, "fixes": dict, "bios": list, "checklist": list, "match": dict}


def _type_errors(name, data):
    errors = []
    for key, kind in TABLES.items():
        if key in data and not isinstance(data[key], kind):
            errors.append(f"{name}: {key} must be a {'table' if kind is dict else 'list of tables'}")
    for key in ("bios", "checklist"):
        if isinstance(data.get(key), list) and not all(isinstance(x, dict) for x in data[key]):
            errors.append(f"{name}: every {key} entry must be a table")
    for entry in data.get("bios") or []:
        if isinstance(entry, dict) and not isinstance(entry.get("facts", {}), dict):
            errors.append(f"{name}: [[bios]] facts must be a table")
    match = data.get("match")
    if isinstance(match, dict):
        for key, kind in LIST_MATCH_KEYS.items():
            if key in match and (not isinstance(match[key], list)
                                 or not all(isinstance(x, kind) for x in match[key])):
                errors.append(f"{name}: match.{key} must be a list of {kind.__name__}s")
        from onspec.detect.firmware import ACPI_ID, model_ids
        for x in match.get("acpi") or [] if isinstance(match.get("acpi"), list) else []:
            if isinstance(x, str) and not ACPI_ID.match(x.upper()):
                errors.append(f"{name}: match.acpi {x!r} is not an ACPI hardware id (such as LATT2021)")
        for x in match.get("fwupd") or [] if isinstance(match.get("fwupd"), list) else []:
            if isinstance(x, str) and not model_ids([x]):
                errors.append(f"{name}: match.fwupd {x!r} is not a model-level id fwupd keeps "
                              "(TBT-…, THUNDERBOLT\\VEN_…&DEV_…, USB\\VID_…&PID_… or a GUID)")
    for key, value in (data.get("fixes") or {}).items() if isinstance(data.get("fixes"), dict) else []:
        if not isinstance(value, str):
            errors.append(f"{name}: fixes.{key} must be text")
    return errors


def _profile_errors(name, data):
    errors = _type_errors(name, data)
    if errors:
        return errors
    if data.get("schema") != 1:
        errors.append(f"{name}: schema must be 1")
    kind = data.get("kind")
    if kind not in KINDS:
        return errors + [f"{name}: unknown kind {kind!r} (use {', '.join(KINDS)})"]
    if not data.get("name"):
        errors.append(f"{name}: no name")
    match = data.get("match")
    if not isinstance(match, dict) or not match:
        errors.append(f"{name}: no [match] table")
    else:
        unknown = set(match) - MATCH_KEYS[kind]
        if unknown:
            errors.append(f"{name}: unknown match keys {sorted(unknown)} for kind {kind}")
        if not any(req <= set(match) for req in REQUIRED_MATCH[kind]):
            errors.append(f"{name}: match needs {' or '.join(str(sorted(r)) for r in REQUIRED_MATCH[kind])}")
    for key, f in (data.get("facts") or {}).items():
        errors += _fact_errors(name, key, f)
    for entry in data.get("bios") or []:
        if not entry.get("version"):
            errors.append(f"{name}: [[bios]] entry without version")
        for key, f in (entry.get("facts") or {}).items():
            errors += _fact_errors(f"{name} (BIOS {entry.get('version')})", key, f)
    for item in data.get("checklist") or []:
        if not (item.get("id") and item.get("text") and _is_url(item.get("source"))):
            errors.append(f"{name}: checklist items need id, text and a source URL")
    return errors


def validate_profiles(directory, placed=False):
    """Every mistake in directory's profiles. placed: also that each file sits at the path its id
    gives it (onspec.index.profile_path), as the shipped profiles must."""
    errors = []
    for path in _files(directory):
        name = os.path.relpath(path, directory)
        try:
            with open(path, "rb") as f:
                data = tomllib.load(f)
        except (OSError, tomllib.TOMLDecodeError) as e:
            errors.append(f"{name}: cannot parse: {e}")
            continue
        found = _profile_errors(name, data)
        if placed and not found:
            where = index.profile_path(data["kind"], data["match"])
            if where is None:
                found = [f"{name}: its match names no id a path can be made from"]
            elif where != name.replace(os.sep, "/"):
                found = [f"{name}: belongs at {where} (a profile's path is its id)"]
        errors += found
    return errors


def _lower(values):
    return {str(v).strip().lower() for v in values or []}


class ProfileSet:
    """The profiles, looked up by key (onspec.index): finding a part's profile costs the same with
    a hundred profiles as with a million."""

    def __init__(self, profiles, newest_commit=None):
        self.by_kind = {k: [p for p in profiles if p.kind == k] for k in KINDS}
        self.newest_commit = newest_commit      # GitHub's commit whose newer versions some profiles use
        self._keyed = {}                        # key -> its profiles, in the order they were given
        self._unkeyed = {k: [] for k in KINDS}  # profiles whose match has no keys: read every time
        self.asked = set()                      # every key looked up: the parts this computer has
        for kind in KINDS:
            for p in self.by_kind[kind]:
                keys = index.keys(kind, p.match)
                if keys is None:
                    self._unkeyed[kind].append(p)
                for key in keys or ():
                    self._keyed.setdefault(key, []).append(p)

    def _first(self, kind, test, *keys):
        """The first profile under any of the keys that passes test, as given order has it."""
        self.asked.update(keys)
        found = [p for key in keys for p in self._keyed.get(key, ())]
        if len(keys) > 1 or self._unkeyed[kind]:
            order = {id(p): n for n, p in enumerate(self.by_kind[kind])}
            found = sorted({id(p): p for p in found + self._unkeyed[kind]}.values(),
                           key=lambda p: order[id(p)])
        for p in found:
            try:
                if test(p.match):
                    return p
            except (TypeError, AttributeError):
                continue
        return None

    def for_cpu(self, cpu):
        """By an Apple chip's own number when the device tree gives it (an M1 Ultra's cores call
        themselves an M1 Max's), else by the processor's model."""
        for model in (cpu.soc, cpu.model):
            found = model is not None and self._first(
                "cpu", lambda m: m.get("vendor") == cpu.vendor and m.get("family") == cpu.family
                and model in m.get("models", []), index.cpu_key(cpu.vendor, cpu.family, model))
            if found:
                return found
        return None

    def for_board(self, board):
        if not board.vendor or not board.name:
            return None
        vendor, name = board.vendor.lower(), board.name.strip().lower()
        exact = self._first("board", lambda m: "name" in m and str(m.get("vendor")).lower() == vendor
                            and str(m.get("name")).lower() == name, index.board_key(board.vendor, board.name))
        if exact:
            return exact
        # the model's machine type, any configuration of it: the start of the board's name on a ThinkPad,
        # of the product's on a laptop whose board has a code of its own
        machine = (getattr(board, "machine", None) or "").strip().lower()
        # whole: the product name where a maker names its models there, a Dell's system code, an HP's board code
        for whole in (machine, (getattr(board, "sku", None) or "").strip().lower(), name):
            if not whole:
                continue
            found = self._first("board", lambda m: str(m.get("vendor")).lower() == vendor
                                and whole in _lower(m.get("products")), index.board_product_key(board.vendor, whole))
            if found:
                return found
        for text in (name, machine):
            kind = text[:index.TYPE_LENGTH]
            if len(kind) < index.TYPE_LENGTH:
                continue
            found = self._first("board", lambda m: str(m.get("vendor")).lower() == vendor
                                and kind in _lower(m.get("types")), index.board_type_key(board.vendor, kind))
            if found:
                return found
        return None

    def for_dimm(self, dimm):
        if not dimm.part_number:
            return None
        return self._first("memory", lambda m: dimm.part_number.strip().lower() in _lower(m.get("part_number")),
                           index.key("memory", "part_number", dimm.part_number))

    def zensmu_tried(self, cpu):
        """Has ZenSMU been run on this processor on a real computer, by OnSpec's own record? Only a
        confirmed fact says so: reports from shares never turn it on."""
        profile = self.for_cpu(cpu) if cpu is not None and cpu.vendor == "AuthenticAMD" else None
        fact = profile.facts.get("zensmu") if profile else None
        return bool(fact and fact.value == "tried" and fact.status == "confirmed")

    def for_gpu(self, gpu):
        """The chip's profile. Card profiles (with a subsystem) are for_gpu_card's."""
        if not gpu.vendor_id or not gpu.device_id:
            return None
        ident = f"{gpu.vendor_id}:{gpu.device_id}".lower()
        return self._first("gpu", lambda m: "subsystem" not in m and ident in _lower(m.get("pci")),
                           index.key("gpu", "pci", ident))

    def for_gpu_card(self, gpu):
        """The board maker's card: chip and subsystem must both match."""
        if not gpu.vendor_id or not gpu.device_id or not gpu.subsystem_id:
            return None
        ident = f"{gpu.vendor_id}:{gpu.device_id}".lower()
        return self._first("gpu", lambda m: ident in _lower(m.get("pci"))
                           and gpu.subsystem_id.lower() in _lower(m.get("subsystem")),
                           index.key("gpu", "pci", ident))

    def for_card_maker(self, gpu):
        """Who made the card, by its subsystem's vendor id: a profile that names a maker and no chip."""
        vendor = (gpu.subsystem_id or "").partition(":")[0].strip().lower()
        if not vendor:
            return None
        return self._first("gpu", lambda m: "pci" not in m and vendor in _lower(m.get("maker")),
                           index.key("gpu", "maker", vendor))

    def for_usb(self, usb_id):
        if not usb_id:
            return None
        return self._first("device", lambda m: usb_id.lower() in _lower(m.get("usb")),
                           index.key("device", "usb", usb_id))

    def for_fwupd(self, device):
        """The part a fwupd device belongs to, by a model-level instance id its profile names (devices only:
        network rows don't take fwupd's reading yet)."""
        ids = _lower(getattr(device, "instance_ids", ()))
        if not ids:
            return None
        return self._first("device", lambda m: ids & _lower(m.get("fwupd")),
                           *sorted(index.key("device", "fwupd", i) for i in ids))

    def midi_identity_ids(self):
        """USB ids of the devices whose profile says to ask them over MIDI: the only ones OnSpec asks."""
        ids = set()
        for p in self.by_kind["device"]:
            f = p.facts.get("installed_version_from")
            if f is not None and f.usable and f.value in MIDI_IDENTITY:
                ids |= _lower(p.match.get("usb"))
        return ids

    def monitor_version_ids(self):
        """EDID ids of the monitors whose profile says to ask them for their version: the only ones OnSpec asks."""
        ids = set()
        for p in self.by_kind["display"]:
            f = p.facts.get("installed_version_from")
            if f is not None and f.usable and f.value == SAMSUNG_DDC:
                ids |= _lower(p.match.get("edid"))
        return ids

    def for_acpi(self, hid):
        """The part an ACPI hardware id names, "LATT2021"."""
        if not hid:
            return None
        return self._first("device", lambda m: hid.lower() in _lower(m.get("acpi")),
                           index.key("device", "acpi", hid))

    def for_display(self, display):
        if not display.edid_mfg or display.edid_product is None:
            return None
        ident = f"{display.edid_mfg}:{display.edid_product:04x}".lower()
        return self._first("display", lambda m: ident in _lower(m.get("edid")),
                           index.key("display", "edid", ident))

    def for_drive(self, drive):
        if not drive.model:
            return None
        return self._first("storage", lambda m: drive.model.strip().lower() in _lower(m.get("model")),
                           index.key("storage", "model", drive.model))

    def for_nic(self, nic):
        if not nic.vendor_id or not nic.device_id:
            return None
        ident = f"{nic.vendor_id}:{nic.device_id}".lower()
        sub = (nic.subsystem_id or "").lower()
        key = index.key("network", nic.bus, ident)
        return (self._first("network", lambda m: sub and ident in _lower(m.get(nic.bus))
                            and sub in _lower(m.get("subsystem")), key)
                or self._first("network", lambda m: "subsystem" not in m and ident in _lower(m.get(nic.bus)), key))

    def fact(self, profile, key, bios_version=None):
        if profile is None:
            return None
        return profile.facts_for_bios(bios_version).get(key)
