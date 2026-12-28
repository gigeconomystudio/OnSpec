# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What lets the profile database grow: a part is looked up by a key made from its own id, a
profile's file path is its id, a part that only has a name is one line, and keys spread evenly over
4,096 shards. Nothing here reads hardware."""
import hashlib
import re

# Per kind, the match lists whose every value is an id of the part, in the order a path is named from.
ID_LISTS = {
    "memory": ("part_number",),
    "gpu": ("pci", "maker"),      # maker: a card maker's PCI vendor id, "1043": who made a card, any card
    "display": ("edid",),
    "storage": ("model",),
    "network": ("pci", "usb", "thunderbolt"),
    "device": ("usb", "fwupd", "acpi"),
}
SHARD_HEX = 3       # 16**3 = 4,096 shards


def key(kind, id_type, value):
    """One lookup key, "gpu:pci:8086:a721". Ids compare without case or outer spaces."""
    return f"{kind}:{id_type}:{str(value).strip().lower()}"


def _whole(n):
    """25.0 as 25: TOML reads a number with a decimal point as a float, and it still means that family."""
    return int(n) if isinstance(n, float) and n.is_integer() else n


def cpu_key(vendor, family, model):
    return f"cpu:{vendor}:{_whole(family)}:{_whole(model)}"


def board_key(vendor, name):
    return f"board:{str(vendor).lower()}:{str(name).lower()}"


TYPE_LENGTH = 4       # a machine type: "21CC"


def board_type_key(vendor, machine_type):
    return f"boardtype:{str(vendor).lower()}:{str(machine_type).strip().lower()}"


def board_product_key(vendor, product):
    return f"boardproduct:{str(vendor).lower()}:{str(product).strip().lower()}"


def keys(kind, match):
    """Every key a profile's [match] answers to, or None when the match isn't shaped as the
    validator requires (such a profile is still found, by reading it)."""
    if not isinstance(match, dict):
        return None
    if kind == "cpu":
        models = match.get("models")
        if "vendor" not in match or "family" not in match or not isinstance(models, list):
            return None
        return [cpu_key(match["vendor"], match["family"], m) for m in models]
    if kind == "board":
        types, products = match.get("types", []), match.get("products", [])
        if "vendor" not in match or not isinstance(types, list) or not isinstance(products, list) \
                or ("name" not in match and not types and not products):
            return None
        return ([board_key(match["vendor"], match["name"])] if "name" in match else []) + \
            [board_type_key(match["vendor"], t) for t in types] + \
            [board_product_key(match["vendor"], p) for p in products]
    if kind not in ID_LISTS:
        return None
    out = []
    for id_type in ID_LISTS[kind]:
        values = match.get(id_type, [])
        if not isinstance(values, list):
            return None
        out += [key(kind, id_type, v) for v in values]
    return out


def match_from_key(lookup_key):
    """(kind, match) for the part a key names, so a part that only has a name can be found like
    any profile; None when it isn't a key."""
    kind, _, rest = str(lookup_key).partition(":")
    try:
        if kind == "cpu":
            vendor, family, model = rest.rsplit(":", 2)
            return (kind, {"vendor": vendor, "family": int(family), "models": [int(model)]}) if vendor else None
        if kind == "board":
            vendor, colon, name = rest.partition(":")
            return (kind, {"vendor": vendor, "name": name}) if vendor and name else None
        if kind == "boardproduct":
            vendor, colon, product = rest.partition(":")
            return ("board", {"vendor": vendor, "products": [product]}) if vendor and product else None
        if kind == "boardtype":
            vendor, colon, machine_type = rest.rpartition(":")
            return ("board", {"vendor": vendor, "types": [machine_type]}) if vendor and machine_type else None
    except ValueError:
        return None
    id_type, colon, value = rest.partition(":")
    if id_type not in ID_LISTS.get(kind, ()) or not value:
        return None
    return kind, {id_type: [value]}


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")


def _id_path(value):
    """An id as two path parts: "8086:a721" is 8086/a721; anything else goes under its first two
    characters, so no folder grows without limit."""
    head, colon, tail = str(value).strip().lower().partition(":")
    if colon and _slug(head) and _slug(tail):
        return f"{_slug(head)}/{_slug(tail)}"
    slug = _slug(value)
    return f"{slug[:2]}/{slug}" if slug else None


def profile_path(kind, match):
    """Where a profile lives under profiles/: its kind, then its first id. Two profiles for one part
    can't both exist. None when the match names no usable id."""
    try:
        if kind == "cpu":
            vendor, rest = _slug(match["vendor"]), f"{int(match['family'])}-{int(match['models'][0])}"
            return f"cpu/{vendor}/{rest}.toml" if vendor else None
        if kind == "board":
            vendor = _slug(match["vendor"])
            if "name" not in match and match.get("types"):     # every configuration of a model: under its first machine type
                first = _slug(sorted(match["types"])[0])
                return f"board/{vendor}/type/{first}.toml" if vendor and first else None
            if "name" not in match:              # a model named by its firmware's product name
                first = _slug(sorted(match["products"])[0])
                return f"board/{vendor}/product/{first}.toml" if vendor and first else None
            name = _slug(match["name"])
            return f"board/{vendor}/{name}.toml" if vendor and name else None
        for id_type in ID_LISTS.get(kind, ()):
            if match.get(id_type):
                path = _id_path(match[id_type][0])
                if path is None:
                    return None
                sub = _slug(match["subsystem"][0]) if match.get("subsystem") else ""
                middle = "" if len(ID_LISTS[kind]) == 1 and id_type not in ("pci", "edid") else f"{id_type}/"
                return f"{kind}/{middle}{path}{'_' + sub if sub else ''}.toml"      # "_": never in a slug
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    return None


def shard(lookup_key):
    """Which of the 4,096 shards a key is in: the start of its SHA-256, so a request for a shard
    tells the server a bucket of parts, never the part."""
    return hashlib.sha256(lookup_key.encode()).hexdigest()[:SHARD_HEX]


def write_records(names):
    """Name-only parts as text, one "key<TAB>name" line each, sorted by key."""
    lines = []
    for k in sorted(names):
        name = names[k]
        if not k or not isinstance(name, str) or not name or re.search(r"[\t\r\n]", k + name):
            raise ValueError(f"not a one-line record: {k!r}")
        lines.append(f"{k}\t{name}\n")
    return "".join(lines)


def read_records(text):
    """{key: name} from write_records' text. Lines that aren't records are skipped."""
    names = {}
    for line in text.split("\n"):
        k, tab, name = line.partition("\t")
        if tab and k and name and not k.startswith("#"):
            names[k] = name
    return names
