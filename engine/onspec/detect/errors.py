# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Hardware trouble in the kernel's log since the computer started.

The log holds private things (network addresses, app names), so only counts
leave this file. Messages about USB drives are left out: unplugging one
without ejecting it logs the same errors as a failing drive.

A Mac's built-in controllers run firmware of their own, which logs the word
"error" in normal use ("RTKit: syslog message: ..."). Its patterns therefore
match whole messages of the Linux drivers (github.com/omacom/linux-aurora),
one for each failure."""
import re
from dataclasses import asdict

from onspec.model import KernelErrors

# NVIDIA's numbers for faults of the card itself: uncorrectable memory errors
# (48, 63, 64, 94, 95), a lost NVLink (74) and a card that stopped answering (79).
CARD_XIDS = "48|63|64|74|79|94|95"
# What the driver of a Mac's controller logs, once, when the controller's firmware stops.
STOPPED = r"RTKit: co-processor (has crashed|crashed without)"

# (kind, what its messages look like, a sample that stands in for one in snapshots)
KINDS = (
    ("cpu_memory", r"^(mce: )?\[Hardware Error\]|^EDAC \S+: \d+ (CE|UE) ", "mce: [Hardware Error]: event"),
    ("pcie_corrected", r"AER: (Multiple )?Correct(able|ed) error|PCIe Bus Error: severity=Correct",
     "pcieport: AER: Correctable error"),
    ("pcie", r"AER: (Multiple )?Uncorrect(able|ed)|PCIe Bus Error: severity=Uncorrect",
     "pcieport: AER: Uncorrectable"),
    ("drive", r"^(blk_update_request: )?(I/O|critical medium) error, dev nvme|^nvme nvme\d+: I/O .*timeout"
              r"|^ata\d+(\.\d+)?: failed command", "I/O error, dev nvme"),
    ("graphics", rf"^NVRM: Xid \([^)]*\): ({CARD_XIDS}),|GPU has fallen off the bus", "NVRM: Xid (PCI): 79,"),
    ("graphics_app", r"^NVRM: Xid \(", "NVRM: Xid (PCI): 31,"),
    ("chip", r"^\S+ \S+: hardware error: \S+ source \d+ \(IRQ \d+\)",
     "apple_soc_edac error-handler: hardware error: chip source 0 (IRQ 0)"),
    # "completion polled" is left out: that request did finish.
    ("drive", rf"^nvme-apple \S+: ({STOPPED}|I/O \d+\(aq:\d+\) timeout(: resetting| in state \d+ CC=)"
              r"|ANS (did not come back after sleep|restart after sleep failed|warm restart failed))",
     "nvme-apple nvme: RTKit: co-processor has crashed"),
    ("graphics", r"^(aurora|asahi) \S+: GPU firmware crashed(, failing|; retaining)",
     "aurora gpu: GPU firmware crashed, failing all jobs"),
    ("graphics_app", r"^(aurora|asahi) \S+: (\*\* GPU timeout|GPU fault) nya", "aurora gpu: GPU fault nya"),
    ("display", r"^apple-dcp \S+: DCP has crashed", "apple-dcp dcp: DCP has crashed"),
    # The graphics and display drivers add their own line, counted above; an unused display controller doesn't matter.
    ("controller", rf"^(?!aurora |asahi |apple-dcp )\S+ \S+: {STOPPED}", "macsmc smc: RTKit: co-processor has crashed"),
    ("crashed_before", r"^macsmc-reboot \S+: PMU logged \d+ boot error", "macsmc-reboot smc: PMU logged 1 boot error"),
)
_KINDS = [(kind, re.compile(pattern), sample) for kind, pattern, sample in KINDS]


# A firmware that reports hardware errors itself ("firmware first", on workstation and server boards)
# has the kernel log them as blocks, "{1}[Hardware Error]: ...", many errors to a block: each starts
# "Error N, type: corrected", says what it is about ("section_type: PCIe error") and names the device.
_BLOCK = re.compile(r"^\{(\d+)\}\[Hardware Error\]:\s+(.*)$")
_BLOCK_ERROR = re.compile(r"^Error \d+, type: (\w+)")
_BLOCK_DEVICE = re.compile(r"^device_id: [0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]$")
_SAMPLES = {kind: sample for kind, _pattern, sample in reversed(KINDS)}      # each kind's first sample


def _classified(messages):
    """(index, kind, a sample that stands in for the line) for every line that reports hardware trouble."""
    blocks = {}                      # block number -> [the open error's type, is it about PCIe]
    for i, message in enumerate(messages):
        block = _BLOCK.match(message)
        if block:
            number, body = block.groups()
            started = _BLOCK_ERROR.match(body)
            if started:
                blocks[number] = [started[1], False]
            elif number in blocks and body.startswith("section_type:"):
                blocks[number][1] = body == "section_type: PCIe error"
            elif number in blocks and blocks[number][1] and _BLOCK_DEVICE.match(body):
                kind = "pcie_corrected" if blocks[number][0] == "corrected" else "pcie"
                blocks[number][1] = False                # one error, one count: it names its device once
                yield i, kind, _SAMPLES[kind]
            continue
        for kind, pattern, sample in _KINDS:
            if pattern.search(message):
                yield i, kind, sample
                break


def _matches(text):
    for _i, kind, sample in _classified(text.splitlines()):
        yield kind, sample


NEAR = 2          # lines of one report sit together; another line may fall between two of them
_TIMED = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)\S* \S+ kernel: (.*)$")


def _events(lines):
    """One entry per report: a machine check takes seven lines and is one event. lines: (when, message)."""
    events, last = [], {}
    for i, kind, sample in _classified([message for _at, message in lines]):
        at, message = lines[i]
        at_line, event = last.get(kind, (None, None))
        if event is None or i - at_line > NEAR:
            event = {"kind": kind, "at": at, "lines": [], "samples": []}
            events.append(event)
        event["lines"].append(message)
        event["samples"].append(sample)
        last[kind] = (i, event)
    return events


def detect_errors(probe):
    text = probe.run("kernel-log")
    if text is None:
        return None
    counts = {f: 0 for f in asdict(KernelErrors()) if f != "events"}
    for kind, _ in _matches(text):
        counts[kind] += 1
    events = _events([(None, line) for line in text.splitlines()])
    if events:
        timed = [m.groups() for m in map(_TIMED.match, (probe.run("kernel-log-timed") or "").splitlines()) if m]
        events = _events(timed) or events
    return KernelErrors(**counts, events=[{k: e[k] for k in ("kind", "at", "lines")} for e in events])


def scrub_kernel_log(text):
    """A stand-in log with the same counts and none of the original text, plus
    the firmware versions the Wi-Fi and Bluetooth drivers loaded and the files r8152 didn't find."""
    from onspec.detect.firmware import loaded_firmware
    from onspec.detect.network import firmware_not_found
    wifi, bluetooth = loaded_firmware(text)
    # each report's lines together and apart from the next, so a snapshot counts the same events
    out = "".join("\n" * (NEAR + 1) + "".join(sample + "\n" for sample in event["samples"])
                  for event in _events([(None, line) for line in text.splitlines()]))
    broadcom = re.fullmatch(r"(\S+) \((\S+)\)", wifi or "")
    if broadcom:
        out += f"brcmfmac: brcmf_c_preinit_dcmds: Firmware: BCM wl0: version {broadcom[1]} FWID {broadcom[2]}\n"
    elif wifi:
        out += f"iwlwifi 0000:00:00.0: loaded firmware version {wifi}\n"
    if bluetooth:
        out += f"Bluetooth: hci0: Firmware Version: {bluetooth}\n"
    for interface, file in firmware_not_found(text).items():
        out += f"r8152 {interface}: unable to load firmware patch {file} (-2)\n"
    return out
