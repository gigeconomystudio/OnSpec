# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Share my hardware: one submission of this computer's parts to OnSpec's
hardware database, filed as a GitHub issue.

OnSpec only builds the submission and never sends it. The panel shows it on the Share page,
and its Send button files it from the panel's own process: with `gh` when it is signed in,
otherwise through OnSpec's relay, otherwise GitHub's issue form, filled in, in the browser.
No `onspec` command publishes anything. Serial numbers, MAC addresses and UUIDs are removed
first, as in `onspec snapshot`."""
import hashlib
import hmac
import json
import os
import re
import shutil
import subprocess
import time
import urllib.parse
from dataclasses import dataclass

from onspec.checks.firmware import _usb_name
from onspec.checks.gpu import built_in
from onspec.state import load_share, mark_shared, state_dir
from onspec.sanitize import sanitize_text

REPO = "gigeconomystudio/OnSpec"
# OnSpec's submission relay (relay/ in the repo): files for people without a GitHub account.
# The panel's Send and automatic sharing use it when gh isn't signed in (qml/Publisher.qml).
RELAY_URL = "https://onspec-submit.gigeconomystudio.workers.dev/submit"
RELEASE = "I release this hardware submission to the public domain (CC0 1.0)"
FIELDS = ("parts", "profiles", "results", "version", "notes")     # the issue form's field ids
HEADINGS = {"parts": "Parts", "profiles": "Draft profiles for parts without one",
            "results": "Check results", "version": "OnSpec version", "notes": "Anything else"}
URL_LIMIT = 7000          # browsers and GitHub cut long addresses
NOTE_LIMIT = 2000         # characters of the optional note


@dataclass
class Submission:
    title: str
    fields: dict
    body: str
    unknown: int = 0
    ids: tuple = ()          # part IDs of the parts without a profile that haven't been shared yet


def _toml(value):
    return json.dumps(value)            # TOML's basic strings, integers and arrays read the same


def _draft(kind, name, match):
    lines = ["schema = 1", f"kind = {_toml(kind)}", f"name = {_toml(name)}", "", "[match]"]
    lines += [f"{key} = {_toml(value)}" for key, value in match.items()]
    return "\n".join(lines)


def _parts(hw, profiles):
    """(kind, name, matched profile or None, match ids) for every part OnSpec can profile."""
    cpu = hw.cpu
    if cpu.name and None not in (cpu.vendor, cpu.family, cpu.model):     # no ids, no profile to match by
        yield "cpu", cpu.name, profiles.for_cpu(cpu), {"vendor": cpu.vendor, "family": cpu.family,
                                                       "models": [cpu.model]}
    if hw.board.name:
        yield "board", hw.board.sold, profiles.for_board(hw.board), {"vendor": hw.board.vendor,
                                                                     "name": hw.board.name}
    seen = set()
    for d in hw.dimms:
        if d.part_number and d.part_number not in seen:
            seen.add(d.part_number)
            yield "memory", d.part_number, profiles.for_dimm(d), {"part_number": [d.part_number]}
    for gpu in hw.gpus:
        if not gpu.vendor_id or not gpu.device_id:      # no PCI id (an ARM chip's graphics): nothing to match by
            continue
        match = {"pci": [f"{gpu.vendor_id}:{gpu.device_id}"]}
        if gpu.subsystem_id and not built_in(gpu):     # built-in graphics: the chip's, in every maker's computer
            match["subsystem"] = [gpu.subsystem_id]
        yield ("gpu", gpu.name or gpu.chip_name or "Graphics", profiles.for_gpu_card(gpu) or profiles.for_gpu(gpu),
               match)
    for drive in hw.drives:
        if drive.model:
            yield "storage", drive.model, profiles.for_drive(drive), {"model": [drive.model]}
    for d in hw.displays:
        if d.edid_mfg and d.edid_product is not None:
            yield ("display", d.model or d.connector, profiles.for_display(d),
                   {"edid": [f"{d.edid_mfg}:{d.edid_product:04x}".lower()]})
    for nic in hw.nics:
        if nic.vendor_id and nic.device_id:
            kind = {"wifi": "Wi-Fi", "wwan": "Mobile broadband"}.get(nic.kind, "Wired network")
            yield ("network", nic.model or f"{kind} adapter ({nic.driver or nic.name})", profiles.for_nic(nic),
                   {nic.bus if nic.bus in ("pci", "usb", "thunderbolt") else "pci":
                    [f"{nic.vendor_id}:{nic.device_id}"]})
    nic_ids = {f"{n.vendor_id}:{n.device_id}" for n in hw.nics}
    for dev in hw.firmware.usb or []:
        if dev.usb_id not in nic_ids and dev.usb_id not in seen:
            seen.add(dev.usb_id)
            name = _usb_name(dev)
            yield "device", name, profiles.for_usb(dev.usb_id), {"usb": [dev.usb_id]}


def part_id(kind, match):
    """A part's ID: its kind and model-level match keys, the same for every copy of that model."""
    return kind + ":" + json.dumps(match, sort_keys=True, separators=(",", ":"))


def unknown_parts(hw, profiles, shared=()):
    """How many of this computer's parts have no profile and haven't been shared: what Share adds."""
    return sum(1 for kind, _name, profile, match in _parts(hw, profiles)
               if profile is None and part_id(kind, match) not in shared)


def build_submission(hw, profiles, results, version, commit=None, secrets=(), note="", shared=(), changed=0):
    """Everything Share sends, and automatic sharing too: this computer's whole configuration."""
    parts, drafts, unknown, ids = [], [], 0, []
    for kind, name, profile, match in _parts(hw, profiles):
        if profile:
            parts.append(f"- {kind}: {name}: matches {profile.name}")
        else:
            unknown += 1
            parts.append(f"- {kind}: {name}: no profile yet")
            drafts.append(_draft(kind, name, match))
            if part_id(kind, match) not in shared:
                ids.append(part_id(kind, match))
    lines = []
    for r in results:
        r = r.to_dict() if hasattr(r, "to_dict") else r
        spec = f" (spec {r['expected']})" if r.get("expected") else ""
        lines.append(f"{r['status']} {r['id']}: {r.get('measured') or '–'}{spec}")
    fields = {"parts": "\n".join(parts),
              "profiles": "\n\n".join(drafts) or "Every part has a profile.",
              "results": "\n".join(lines) or "No results.",
              "version": version_line(version, commit, getattr(profiles, "newest_commit", None), changed)}
    fields = {k: sanitize_text(v, secrets) for k, v in fields.items()}
    where = hw.board.sold or hw.cpu.name or "this computer"
    title = sanitize_text(f"Hardware: {unknown} part{'s' if unknown != 1 else ''} without a profile ({where})"
                          if unknown else f"Hardware: confirming {where}", secrets)
    return with_note(Submission(title, fields, body_of(fields), len(ids), tuple(ids)), note, secrets)


def version_line(version, commit=None, newest_commit=None, changed=0):
    """"OnSpec 0.5.1 (eb88893)", how many files differ from that commit (never which: file names in a
    home checkout are the person's business), and the GitHub commit whose newer firmware versions it
    used, if any: a report then says which versions its rows were judged against."""
    line = f"OnSpec {version}" + (f" ({commit})" if commit else "")
    if changed:
        line += f", {changed} file{'s' if changed != 1 else ''} changed"
    return line + (f", with firmware versions from GitHub at {newest_commit}" if newest_commit else "")


def body_of(fields):
    body = "\n\n".join(f"### {HEADINGS[k]}\n\n```\n{fields[k]}\n```" for k in FIELDS if k in fields)
    return body + f"\n\n### Public domain\n\n- [x] {RELEASE}\n"


def with_note(sub, note, secrets=()):
    """The submission with the person's note as "Anything else": cleaned like the rest, and capped."""
    note = (note or "").strip()[:NOTE_LIMIT].strip()
    if not note:
        return sub
    fields = dict(sub.fields, notes=sanitize_text(note, secrets))
    return Submission(sub.title, fields, body_of(fields), sub.unknown, sub.ids)


def read_note(stream):
    """The panel's note: one line on stdin holding a JSON string, never a program argument."""
    try:
        note = json.loads(stream.readline(NOTE_LIMIT * 8) or '""')
    except ValueError:
        return ""
    return note if isinstance(note, str) else ""


PREVIEWS = ("share-preview.json", "auto-preview.json")     # the Share page's, and automatic sharing's


def _preview_file(name=PREVIEWS[0]):
    return state_dir() / name


TOKEN = re.compile(r"[0-9a-f]{64}")
HOLD_DAYS = 1             # a held copy the panel never reported on is dropped after this


def _held_file(token):
    """Where a submission the panel is filing waits, under its token, until the panel says it went:
    a new preview or another check meanwhile can't make the send count for nothing."""
    return state_dir() / "sending" / f"{token}.json"


def _write_private(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)


def save_preview(sub, name=PREVIEWS[0]):
    """Keep the exact submission about to be shown or sent, readable only by its owner; its
    fingerprint is the token the panel hands back to add the note, or to say it went."""
    text = json.dumps({"title": sub.title, "fields": sub.fields, "unknown": sub.unknown, "ids": list(sub.ids)},
                      sort_keys=True)
    _write_private(_preview_file(name), text)
    return hashlib.sha256(text.encode()).hexdigest()


def _find(token):
    """(saved text, file) of the preview or held copy whose fingerprint is `token`; else (None, None)."""
    if not isinstance(token, str) or not TOKEN.fullmatch(token):
        return None, None
    for path in [_preview_file(name) for name in PREVIEWS] + [_held_file(token)]:
        try:
            text = path.read_text()
        except OSError:
            continue
        if hmac.compare_digest(hashlib.sha256(text.encode()).hexdigest().encode(), token.encode()):
            return text, path
    return None, None


def load_preview(token):
    """The saved submission whose fingerprint is `token`; otherwise None."""
    text, _path = _find(token)
    if text is None:
        return None
    try:
        data = json.loads(text)
        fields = {k: v for k, v in data["fields"].items() if k in FIELDS and isinstance(v, str)}
        return Submission(str(data["title"]), fields, body_of(fields), int(data["unknown"]),
                          tuple(str(i) for i in data["ids"]))
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def _hold(token, automatic=False):
    """Keep the submission `token` names while the panel files it; drop copies it never reported on.
    automatic: automatic sharing is filing it, which a marker beside the copy says."""
    text, _path = _find(token)
    if text is None:
        return
    folder = _held_file(token).parent
    try:
        for old in folder.iterdir():
            if old.stat().st_mtime < time.time() - HOLD_DAYS * 86400:
                old.unlink()
    except OSError:
        pass
    _write_private(_held_file(token), text)
    marker = _held_file(token).with_suffix(".auto")
    if automatic:
        _write_private(marker, "")
    else:
        marker.unlink(missing_ok=True)


FILING_SECONDS = 120      # a share handed to the panel this recently is taken to be on its way


def _in_flight(ids, automatic_only=False):
    """Is the panel already filing these parts? It reports a share as sent only once GitHub has
    answered, and another check or a press of Send in between must not file them twice.
    automatic_only: count only what automatic sharing is filing, so a Send that failed can be
    pressed again (the panel itself allows one Send at a time)."""
    ids = set(ids)
    if not ids:
        return False
    try:
        held = list(_held_file("0" * 64).parent.iterdir())
    except OSError:
        return False
    for path in held:
        if path.suffix != ".json" or (automatic_only and not path.with_suffix(".auto").exists()):
            continue
        try:
            if path.stat().st_mtime < time.time() - FILING_SECONDS:
                continue
            if ids <= {str(i) for i in json.loads(path.read_text())["ids"]}:
                return True
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return False


def form_url(sub):
    query = {"template": "hardware.yml", "title": sub.title, **sub.fields}
    url = f"https://github.com/{REPO}/issues/new?" + urllib.parse.urlencode(query)
    if len(url) > URL_LIMIT:            # the results are the longest; the parts and drafts matter most
        query["results"] = "Too long for the address; run `onspec check` and paste it here."
        url = f"https://github.com/{REPO}/issues/new?" + urllib.parse.urlencode(query)
    return url


def _gh_signed_in():
    if not shutil.which("gh"):
        return False
    try:
        return subprocess.run(["gh", "auth", "status"], capture_output=True, timeout=15).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def via(has_gh=None, relay=None):
    """How the panel will send: "gh" when it's signed in, else "relay", else "form" (the browser)."""
    if (has_gh or _gh_signed_in)():
        return "gh"
    return "relay" if (bool(RELAY_URL) if relay is None else relay) else "form"


def relay_payload(sub):
    return {"title": sub.title, "fields": sub.fields, "release": RELEASE}


def outgoing(sub, has_gh=None, relay=None):
    """Everything the panel's Send needs to file `sub`, and nothing it could run: the issue's
    title, body and labels for gh, the relay's endpoint and payload, and the form to open."""
    return {"title": sub.title, "body": sub.body, "labels": [], "via": via(has_gh, relay), "relay": "submit",
            "payload": relay_payload(sub), "form_url": form_url(sub)}


def preview(sub, has_gh=None):
    """What the panel's Share page shows before Send: everything Send files but the person's note,
    which they type there. And the token for finishing it with that note."""
    # The page lists the parts, then shows the rest of the report as it is filed, under the same headings.
    sections = [{"heading": HEADINGS[k], "text": sub.fields[k]} for k in FIELDS
                if k in sub.fields and k not in ("parts", "notes")]
    return {"title": sub.title, "fields": sub.fields, "sections": sections, "release": RELEASE, "unknown": sub.unknown,
            "gh": (has_gh or _gh_signed_in)(), "relay": bool(RELAY_URL), "auto": load_share()["auto"],
            "noticed": load_share()["noticed"], "token": save_preview(sub)}


def finalize(token, note, secrets=(), has_gh=None, relay=None):
    """Send on the Share page: the previewed submission with the person's note, ready for the panel
    to file; None if `token` isn't the preview's (it changed: show it again)."""
    sub = load_preview(token)
    if sub is None or (sub.ids and set(sub.ids) <= load_share()["shared"]) or _in_flight(sub.ids, automatic_only=True):
        return None                   # changed, or automatic sharing filed (or is filing) these parts
    _hold(token)
    return outgoing(with_note(sub, note, secrets), has_gh, relay)


def mark_sent(token):
    """The panel filed the submission `token` names: its parts no longer count as new."""
    sub = load_preview(token)
    if sub is None:
        return False
    mark_shared(sub.ids)
    for path in (_held_file(token), _held_file(token).with_suffix(".auto")):
        try:
            path.unlink()
        except OSError:
            pass
    return True


def auto_outgoing(sub, has_gh=None, relay=None):
    """After a check: parts never shared before, ready for the panel to file without asking, unless
    the person turned automatic sharing off or hasn't seen its notice yet. With neither gh nor the
    relay, the orange Share button waits."""
    new = len(sub.ids)
    share = load_share()
    if not share["noticed"]:          # the panel shows the one-time notice first
        return {"send": False, "new": new, "reason": "notice"}
    if not share["consented"]:
        return {"send": False, "new": new, "reason": "off"}
    if not new:
        return {"send": False, "new": 0, "reason": ""}
    if _in_flight(sub.ids):
        return {"send": False, "new": new, "reason": "sending"}
    out = outgoing(sub, has_gh, relay)
    if out["via"] == "form":
        return {"send": False, "new": new, "reason": "no-gh"}
    token = save_preview(sub, PREVIEWS[1])
    _hold(token, automatic=True)
    return {"send": True, "new": new, "token": token, "outgoing": out}


def show(sub):
    """`onspec submit` in a terminal: the whole submission, and where to send it from. Sends nothing."""
    print(f"{sub.title}\n\n{sub.body}")
    print("This is what Share Spec in OnSpec's panel sends to OnSpec's public hardware database on GitHub.\n"
          "Serial numbers, MAC addresses and UUIDs have been removed; everything sent is shown above.\n")
    print("Nothing was sent. To share it, press Send on the Share Spec page in OnSpec's panel, or open\n"
          f"GitHub's form, filled in, and press Submit there:\n{form_url(sub)}")
    return 0
