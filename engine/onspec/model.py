# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""OnSpec's own data model. Detectors fill it; checks read it.

None always means "could not be read", never "off" or "zero".
"""
from dataclasses import asdict, dataclass, field
from enum import StrEnum


class Status(StrEnum):
    PASS = "pass"
    WARN = "warn"
    FAIL = "fail"
    INFO = "info"
    CANT_VERIFY = "cant_verify"
    NA = "not_applicable"


@dataclass
class CheckResult:
    id: str
    category: str
    title: str
    status: Status
    measured: str | None = None
    expected: str | None = None
    why: str = ""
    fix: str | None = None
    note: str | None = None
    source: str | None = None
    action: str | None = None    # what the panel can do: setup, confirm, unconfirm, update-firmware, update-system,
                                 # load-firmware
    link: str | None = None      # the maker's page with the update, when Linux can't install it
    choice: str | None = None    # what keep/unkeep saves: a choice tied to this part and this value
    brief: str | None = None     # a few words for the part's tile
    gauge: dict | None = None    # {value, spec, limit}: limit means "stay under", else "reach"
    quiet: bool = False          # nothing to report: judged and remembered, but not listed (docs/panels.md)
    performance: str | None = None   # does the part run at its rating: met, below, unread, unused (performance.py)
    short: str | None = None     # the title under its part's heading, where the heading already names the part
    in_heading: bool = False     # said by the part's heading, so not listed as a row beneath it
    fold: str | None = None      # rows the page folds into one line: "hubs" (USB hubs and nameless dock chips)

    def to_dict(self):
        d = asdict(self)
        d["status"] = str(self.status)
        return d


@dataclass
class Cpu:
    vendor: str | None = None
    family: int | None = None
    model: int | None = None
    name: str | None = None
    microcode: str | None = None
    flags: frozenset = frozenset()
    freq_driver: str | None = None
    boost: bool | None = None
    cstates: list = field(default_factory=list)
    acpi_cppc: bool = False
    soc: int | None = None          # an Apple chip's own number, from the device tree: 0x8103 (T8103) is the M1
    cores: int | None = None
    threads: int | None = None
    clusters: list = field(default_factory=list)    # an ARM chip's kinds of core: (count, top MHz), slowest first
    max_mhz: int | None = None


@dataclass
class Smu:
    """What ZenSMU could read here (detect/smu.py): ok, absent, no_driver, unsupported or failed."""
    fclk: str = "absent"
    limits: str = "absent"
    said: str | None = None          # the tool's own words when it refused


@dataclass
class CpuLimits:
    """How much power the board lets the CPU draw, and the chip's own rating."""
    power_w: int | None = None
    tdp_w: int | None = None
    scalar: int | None = None      # AMD's boost scalar; 1 is stock


def _tidy_machine(machine):
    """A firmware's product name without its filler: ASUS writes "VivoBook_ASUSLaptop X515EA_X515EA"
    for a VivoBook X515EA."""
    words = []
    for word in (machine or "").replace("_", " ").split():
        if word.lower() != "asuslaptop" and (not words or word.lower() != words[-1].lower()):
            words.append(word)
    return " ".join(words)


@dataclass
class Board:
    vendor: str | None = None
    name: str | None = None
    bios_version: str | None = None
    bios_date: str | None = None
    product: str | None = None     # what people call the computer, where the board's name is the maker's code
    machine: str | None = None     # the model number its firmware reports where the board has a code of its own ("82JU")
    sku: str | None = None         # the firmware's system code, "0A36": what Dell's own lists name a model by
    family: str | None = None      # a laptop's sold name from its firmware, "ThinkPad X1 Carbon Gen 10"; never a placeholder

    @property
    def sold(self):
        """The name as sold beside the maker's model number, "ThinkPad T14 Gen 3, 21AH00CCUS": what a
        share and a page's heading call the computer. shown stays what saved values compare by."""
        if self.product:              # its device tree already gives the whole name
            return self.shown
        family, machine = getattr(self, "family", None), _tidy_machine(getattr(self, "machine", None))
        # Dell, HP and ASUS write the sold name as the product name ("Latitude 7420"); a code ("82JU") isn't one.
        words = machine.split()
        if len(words) >= 2 and any(w.isalpha() and len(w) >= 3 for w in words) \
                and (not family or family.lower() in machine.lower()):
            family = machine
        if not family or not self.shown or family == self.shown:
            return self.shown
        if self.shown.lower() in family.lower():          # the sold name already holds the model number
            return family
        return f"{family}, {self.shown}"

    @property
    def shown(self):
        return self.product or self.name


@dataclass
class Platform:
    uefi: bool | None = None
    secure_boot: bool | None = None
    tpm_version: int | None = None
    kvm: bool = False
    iommu: bool = False
    mem_total_kb: int | None = None
    swap_total_kb: int | None = None
    kernel: str | None = None
    boot_id: str | None = None
    chassis_type: int | None = None     # SMBIOS number; see laptop
    old_microcode: bool | None = None

    @property
    def laptop(self):
        return self.chassis_type in (8, 9, 10, 11, 14, 30, 31, 32)


@dataclass
class KernelErrors:
    """How many messages of each kind the kernel logged since the computer started."""
    cpu_memory: int = 0
    pcie: int = 0
    pcie_corrected: int = 0
    drive: int = 0
    graphics: int = 0
    graphics_app: int = 0       # an app's mistake, not the card's
    chip: int = 0               # an Apple chip's own error reporter
    display: int = 0            # a Mac's display controller stopped
    controller: int = 0         # another of a Mac's built-in controllers stopped
    crashed_before: int = 0     # a Mac's power chip noted a failed start or a crash before this start
    # one entry per report, however many lines it took: {"kind", "at" (when the log gave a time), "lines"}
    events: list = field(default_factory=list, compare=False)


@dataclass
class SoundDevice:
    """Something sound goes through: a controller on the board, a graphics card's HDMI sound, a USB device."""
    bus_id: str                         # "0000:2e:00.4", or "card0" for a USB device
    bus: str                            # "pci" or "usb"
    name: str | None = None
    vendor_id: str | None = None
    device_id: str | None = None
    driver: str | None = None
    card: str | None = None             # Linux's sound card for it, "NVidia": programs play through this
    codec: str | None = None            # "Nvidia GPU 9a HDMI/DP"
    skipped: bool = False               # Linux's driver said it leaves this device off on purpose
    cards_listed: bool = True           # False when Linux's list of sound cards wasn't read
    card_name: str | None = None        # the card's name in that list, "HDA NVidia"


@dataclass
class PciDevice:
    bus_id: str
    kind: str
    vendor_id: str | None = None
    device_id: str | None = None
    name: str | None = None             # the PCI list's name, "AMD Starship/Matisse HD Audio Controller"


@dataclass
class Hardware:
    cpu: Cpu = field(default_factory=Cpu)
    board: Board = field(default_factory=Board)
    platform: Platform = field(default_factory=Platform)
    dimms: list = field(default_factory=list)
    spds: list = field(default_factory=list)
    gpus: list = field(default_factory=list)
    drives: list = field(default_factory=list)
    nics: list = field(default_factory=list)
    displays: list = field(default_factory=list)
    sensors: list = field(default_factory=list)
    fclk_mhz: int | None = None
    cpu_limits: CpuLimits | None = None
    smu: Smu | None = None           # None where ZenSMU doesn't apply, and in reports from before it was asked
    dimm_slots: int | None = None
    errors: KernelErrors | None = None
    undriven: list | None = None        # PciDevice entries that should have a driver
    sound: list = field(default_factory=list)
    firmware: "Firmware" = field(default_factory=lambda: Firmware())
    thunderbolt: list = field(default_factory=list)     # ThunderboltDevice entries, the computer's own left out
    batteries: list = field(default_factory=list)       # Battery entries: the computer's own, not a mouse's
    parts: list = field(default_factory=list)           # Part entries: what no other list here covers
    cpu_busy_cores: float | None = None  # cores' worth of other work while a hot CPU reading settled


@dataclass
class Part:
    kind: str                      # "keyboard", "camera", "usb"…: a key of checks/devices.py's TITLES, "usb" or "hub"
    name: str | None = None        # the model's name, never one its owner gave it
    driver: str | None = None      # None: no driver has claimed it
    usb_id: str | None = None      # "291a:8365", for a part on USB
    count: int = 1
    state: str | None = None       # a Mac's Touch ID, as Omarchy's Mac support recorded it: "unsupported:m1-family"
    firmware: str | None = None    # a Mac's Bluetooth chip, asked directly: "004.001.252 build 3351"
    used: int = 0                  # USB-C ports with something plugged in
    driver_version: str | None = None      # its own, for a driver that has one; the rest are part of the kernel
    own_module: bool = False       # built outside the kernel (DKMS), so the kernel's version isn't its version
    release: str | None = None     # a USB device's release number, "1.14"
    billboard: bool = False        # a dock's USB Billboard chip: it only says what the dock is


@dataclass
class Dimm:
    locator: str | None = None
    bank: str | None = None
    size_bytes: int | None = None
    type: str | None = None
    manufacturer: str | None = None
    part_number: str | None = None
    speed_mts: int | None = None
    configured_mts: int | None = None
    serial: str | None = None      # shown on this computer only: snapshots and shares leave it out

    @property
    def in_chip(self):
        """Built in to the processor's package (Apple Silicon), not a stick or chips on the board."""
        return self.locator == "SoC"


@dataclass
class Spd:
    address: str
    jedec_mts: int | None = None
    xmp_mts: int | None = None
    timings: str | None = None      # the rated profile's: "18-22-22-42"
    volts: float | None = None
    part_number: str | None = None


@dataclass
class PciLink:
    cur_gen: int | None = None
    cur_width: int | None = None
    max_gen: int | None = None
    max_width: int | None = None
    port_max_gen: int | None = None
    port_max_width: int | None = None

    @staticmethod
    def _min(*values):
        known = [v for v in values if v is not None]
        return min(known) if known else None

    @property
    def expected_gen(self):
        return self._min(self.max_gen, self.port_max_gen)

    @property
    def expected_width(self):
        return self._min(self.max_width, self.port_max_width)


@dataclass
class Gpu:
    bus_id: str
    vendor_id: str | None = None
    device_id: str | None = None
    name: str | None = None
    driver_version: str | None = None
    vbios: str | None = None
    subsystem_id: str | None = None     # the card maker's PCI subsystem, "1458:4041"
    power_default_w: float | None = None
    power_limit_w: float | None = None
    link: PciLink = field(default_factory=PciLink)
    nv_gen_max: int | None = None
    nv_width_max: int | None = None
    bar_max_mib: int | None = None
    vram_mib: int | None = None
    driver: str | None = None           # the kernel driver running it: "nvidia", "i915"
    external: bool = False              # behind a port for plug-in devices (Thunderbolt, USB4)
    chip_name: str | None = None        # the PCI database's name, "Intel Raptor Lake-P [UHD Graphics]"
    clock_top_mhz: int | None = None    # the chip's own top graphics clock (Intel: RP0)
    clock_cap_mhz: int | None = None    # the top clock Linux currently allows
    soc: bool = False                   # part of an ARM chip, on no PCI bus (Apple Silicon's)
    cores: int | None = None            # switched-on graphics cores (Apple's)
    generation: str | None = None       # Apple's graphics generation, "G13G"
    max_mhz: int | None = None


@dataclass
class ThunderboltDevice:
    """A device on a Thunderbolt or USB4 port, such as a graphics card enclosure or a dock."""
    name: str                           # the kernel's: domain and route, "0-1"
    vendor_name: str | None = None
    device_name: str | None = None
    generation: int | None = None       # 1 to 3: Thunderbolt 1 to 3; 4: USB4, Thunderbolt 4 included
    lane_gbps: float | None = None      # each lane's speed
    lanes: int | None = None
    authorized: bool | None = None      # whether it was let in (its PCIe connection is up)
    pci: list = field(default_factory=list)     # PCI addresses of the devices it carries

    @property
    def depth(self):
        """How many cables from the computer: each hop is a byte of the route."""
        route = self.name.partition("-")[2]
        return 0 if route in ("", "0") else (len(route) + 1) // 2

    @property
    def gbps(self):
        return self.lane_gbps * self.lanes if self.lane_gbps and self.lanes else None

    @property
    def label(self):
        vendor, device = self.vendor_name or "", self.device_name or ""
        if device.lower().startswith(vendor.lower()):
            vendor = ""
        return " ".join(x for x in (vendor, device) if x) or f"Thunderbolt device {self.name}"


@dataclass
class Drive:
    name: str
    kind: str
    model: str | None = None
    firmware: str | None = None
    link: PciLink | None = None
    slotted: bool = True           # False: built into the computer, on no PCIe slot (an Apple Silicon Mac's)
    smart: dict | None = None
    warn_temp_c: float | None = None
    trim: bool | None = None
    trim_how: str | None = None    # "weekly" (fstrim.timer) or "continuous" (the root's discard option)
    rotational: bool = False       # a hard disk, not an SSD
    ata: dict | None = None        # a SATA drive's own health report, as udisks2 last read it
    ata_unread: str | None = None  # why there is none: "off" (switched off on the drive), "not yet"
    size_bytes: int | None = None


@dataclass
class Nic:
    name: str
    kind: str
    bus: str
    vendor_id: str | None = None
    device_id: str | None = None
    driver: str | None = None
    state: str | None = None
    speed_mbps: int | None = None
    wifi: dict | None = None
    firmware: str | None = None         # wired and Wi-Fi adapters, from ethtool; modems, from ModemManager
    ethtool_read: bool = False     # ethtool answered (so a missing firmware version is the adapter's)
    subsystem_id: str | None = None     # a PCI card maker's subsystem, "8086:0090": which module on a shared chip
    modem_state: str | None = None      # ModemManager's state for a modem: "disabled", "registered", "connected"…
    fcc_unlock: str | None = None       # "off": ModemManager has an FCC unlock for this modem, not turned on; or "on"
    model: str | None = None            # the adapter's own name: the PCI database's, or the USB device's
    missing_firmware: str | None = None # the firmware file its driver asked for and didn't find, "rtl_nic/rtl8153b-2.fw"

    @property
    def in_use(self):
        """Up; a modem's link reports "unknown" even while it's up, so ModemManager's state counts too."""
        return self.state == "up" or self.modem_state == "connected"


@dataclass
class Display:
    connector: str
    make: str | None = None
    model: str | None = None
    edid_mfg: str | None = None
    edid_product: int | None = None
    edid_name: str | None = None
    edid_vmax_hz: int | None = None
    size_in: int | None = None     # the screen's diagonal in inches, from the size its EDID gives
    width: int = 0
    height: int = 0
    refresh_hz: float = 0.0
    best_refresh_hz: float | None = None
    vrr_on: bool | None = None
    vrr_capable: bool | None = None
    hdr_capable: bool | None = None
    gpu_bus_id: str | None = None       # the graphics chip it is plugged into
    firmware: str | None = None         # its own answer, asked only when its profile says it gives one


@dataclass
class Sensor:
    chip: str
    label: str
    kind: str
    value: float
    crit: float | None = None     # the chip's own critical limit (tempN_crit), when it reports one


@dataclass
class Battery:
    name: str                           # the kernel's: "BAT0"
    health_percent: int | None = None   # what a full charge holds now, of what it was designed to hold
    cycles: int | None = None
    maker: str | None = None
    model: str | None = None
    design_wh: float | None = None      # what it was built to hold


@dataclass
class UsbDevice:
    path: str                 # sysfs name, "3-4.2.1.4"
    vendor_id: str            # "194f"
    product_id: str           # "0303"
    maker: str | None = None
    product: str | None = None
    release: str | None = None    # bcdDevice, "10.02": the maker's release number, not always the firmware's
    release_hex: str | None = None    # the same two bytes read as plain numbers: 0112 is "1.18"

    @property
    def usb_id(self):
        return f"{self.vendor_id}:{self.product_id}"


@dataclass
class FwupdDevice:
    name: str | None
    vendor: str | None
    version: str | None
    plugin: str
    usb_id: str | None = None     # from a VID_/PID_ or VEN_/DEV_ instance id
    supported: bool = False       # fwupd's catalog knows this device
    update: str | None = None     # newest version on offer
    updatable: bool = False       # fwupd could install firmware on it
    updates_known: bool = True    # False when fwupd's list of updates could not be read
    instance_ids: tuple = ()      # model-level ids, "TBT-005ADE49": what profiles' match.fwupd names


@dataclass
class FirmwarePackage:
    name: str
    installed: str
    newest: str                   # the local repo database's version; equal when current


@dataclass
class Firmware:
    usb: list | None = None        # UsbDevice
    fwupd: list | None = None      # FwupdDevice
    packages: list | None = None   # FirmwarePackage, firmware packages only
    wifi: str | None = None        # version the Wi-Fi driver loaded
    bluetooth: str | None = None
    bluetooth_usb_id: str | None = None    # the Bluetooth adapter's USB id, "8087:0029"
    bluetooth_adapter: str | None = None   # its name: its own, else the USB database's ("Intel AX200 Bluetooth")
    fwupd_catalog: str | None = None   # the day fwupd last downloaded LVFS's catalog, "2026-12-21" (UTC)
    acpi: list | None = None       # ACPI hardware ids present, "LATT2021": parts no driver or bus names
    apple: dict = field(default_factory=dict)      # a Mac's own firmware versions, by part (detect.firmware)
    midi: dict | None = None       # {usb id: the four version bytes of its MIDI identity reply, "0F 01 00 01",
                                   # or None when it didn't answer}; None when no device was asked
