# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Network adapters from sysfs, plus the Wi-Fi link rate from `iw`.

Never reads MAC addresses, and keeps nothing from `iw` but the frequency and
bit rates (the SSID and access point address are personal)."""
import json
import os
import re

from onspec.detect.gpu import _chip_name
from onspec.detect.pci import pci_id
from onspec.model import Nic

NET = "/sys/class/net"


def _strip(text):
    return text.strip() or None if text else None


def _driver(probe, iface):
    m = re.search(r"^DRIVER=(\S+)", probe.read(f"{NET}/{iface}/device/uevent") or "", re.M)
    return m[1] if m else None


def _speed(probe, iface):
    try:
        speed = int((probe.read(f"{NET}/{iface}/speed") or "").strip())
    except ValueError:
        return None
    return speed if speed > 0 else None


def _wifi(probe, iface):
    text = probe.run("iw-link", iface)
    if not text or not text.startswith("Connected"):
        return None
    out = {}
    for key, label in (("freq_mhz", "freq"), ("rx_mbps", "rx bitrate"), ("tx_mbps", "tx bitrate")):
        m = re.search(rf"^\s*{label}:\s*([\d.]+)", text, re.M)
        out[key] = float(m[1]) if m else None
    return out


def _firmware(probe, iface):
    """(firmware version or None, whether ethtool answered at all)."""
    text = probe.run("ethtool-info", iface)
    m = re.search(r"^firmware-version:[ \t]*(.*)$", text or "", re.M)
    value = m[1].strip() if m else ""
    if re.search(r"^driver:[ \t]*iwlwifi[ \t]*$", text or "", re.M):
        value = value.split(" ")[0]          # the file it came from follows
    if re.search(r"^driver:[ \t]*igc[ \t]*$", text or "", re.M):
        value = _igc_nvm(value)
    return (value if value and value.upper() != "N/A" else None), text is not None


def _igc_nvm(value):
    """Intel's igc reports "<NVM word 5>:<PHY firmware>" in hex. The word is the NVM version as
    major in the top nibble and minor in BCD in the low byte (0x1057 is 1.57), as FreeBSD decodes it."""
    m = re.fullmatch(r"([0-9a-fA-F]{1,4}):[0-9a-fA-F]+", value)
    if not m:
        return value
    word = int(m[1], 16)
    if word & 0x0F00:
        return value
    return f"{word >> 12}.{word & 0xFF:02x}"


R8152 = "/sys/bus/usb/drivers/r8152"      # Realtek's USB network adapters
USB_INTERFACE = r"\d+-\d+(?:\.\d+)*:\d+\.\d+"
# Only -2 (ENOENT): the file isn't there. Any other number is a file that is there and didn't load.
_NOT_FOUND = re.compile(rf"^r8152 ({USB_INTERFACE})(?: [^:]+)?: unable to load firmware patch "
                        r"(rtl_nic/[a-z0-9][a-z0-9-]*\.fw) \(-2\)$")


def firmware_not_found(text):
    """{USB interface: firmware file} for each file the r8152 driver logged that it couldn't find."""
    return {m[1]: m[2] for m in map(_NOT_FOUND.match, (text or "").splitlines()) if m}


def usb_interface(probe, iface):
    """The USB interface ("1-1.1:1.0") the r8152 driver runs this network adapter on, or None."""
    for path in probe.glob(f"{R8152}/*/net/{iface}"):
        name = path.split("/")[-3]
        if re.fullmatch(USB_INTERFACE, name):
            return name
    return None


def _missing_firmware(probe, iface):
    return firmware_not_found(probe.run("kernel-log")).get(usb_interface(probe, iface))


MODEM_FIELDS = ("manufacturer", "model", "revision", "hardware-revision", "state", "power-state")
FCC_AVAILABLE = "/usr/share/ModemManager/fcc-unlock.available.d"
FCC_ENABLED = ("/etc/ModemManager/fcc-unlock.d", "/usr/lib/ModemManager/fcc-unlock.d")


def scrub_modem(text):
    """Only the modem's maker, model and firmware: ModemManager's output holds its IMEI, SIM and numbers."""
    try:
        generic = json.loads(text or "")["modem"]["generic"]
    except (ValueError, KeyError, TypeError):
        return ""
    return json.dumps({"modem": {"generic": {k: generic.get(k) for k in MODEM_FIELDS if isinstance(generic, dict)}}})


def modem_state(text):
    """ModemManager's state for the modem ("disabled", "registered", "connected"…), or None."""
    try:
        state = json.loads(text or "")["modem"]["generic"]["state"]
    except (ValueError, KeyError, TypeError):
        return None
    return state if isinstance(state, str) and state else None


def fcc_unlock(probe, vendor, device):
    """Lenovo, Dell and HP ship modems FCC-locked: ModemManager switches one on only after an
    unlock script runs. "off" when ModemManager has one for this modem that isn't turned on."""
    if not vendor or not device:
        return None
    ident = f"{vendor}:{device}".lower()
    if not probe.exists(f"{FCC_AVAILABLE}/{ident}") or _wwan_radio_blocked(probe):
        return None
    return "on" if any(probe.exists(f"{d}/{ident}") for d in FCC_ENABLED) else "off"


def _wwan_radio_blocked(probe):
    """The mobile radio switched off (airplane mode, rfkill): a modem off for that isn't locked."""
    for kind in probe.glob("/sys/class/rfkill/*/type"):
        if (probe.read(kind) or "").strip() == "wwan":
            base = kind.rsplit("/", 1)[0]
            if "1" in ((probe.read(f"{base}/soft") or "").strip(), (probe.read(f"{base}/hard") or "").strip()):
                return True
    return False


def modem_revision(text):
    """The modem's firmware revision from ModemManager; some modems add lines after it."""
    try:
        revision = json.loads(text or "")["modem"]["generic"]["revision"]
    except (ValueError, KeyError, TypeError):
        return None
    lines = str(revision or "").strip().splitlines()
    return (lines[0].strip() or None) if lines else None


def _subsystem(probe, dev):
    """The card maker's PCI subsystem, "8086:0090": one chip id can be several modules."""
    vendor, device = pci_id(probe.read(f"{dev}/subsystem_vendor")), pci_id(probe.read(f"{dev}/subsystem_device"))
    return f"{vendor}:{device}".lower() if vendor and device else None


PCI_SLOT = re.compile(r"^PCI_SLOT_NAME=([0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7])$", re.M)


def _model(probe, bus, dev, vendor):
    """The adapter's own name: the PCI database's for a PCI adapter, the device's own for USB."""
    if bus == "pci":
        slot = PCI_SLOT.search(probe.read(f"{dev}/uevent") or "")
        return _chip_name(probe, slot[1], (vendor or "").lower()) if slot else None
    if bus == "usb":
        maker, product = _strip(probe.read(f"{dev}/../manufacturer")), _strip(probe.read(f"{dev}/../product"))
        if not product:
            return None
        return f"{maker} {product}" if maker and maker.lower() not in product.lower() else product
    return None


def detect_nics(probe):
    nics = []
    for path in probe.glob(f"{NET}/*"):
        iface = os.path.basename(path)
        if not probe.exists(f"{path}/device"):
            continue          # virtual: lo, bridges, tunnels, containers
        wireless = probe.exists(f"{path}/wireless") or probe.exists(f"{path}/phy80211")
        modem = re.search(r"^DEVTYPE=wwan$", probe.read(f"{path}/uevent") or "", re.M) is not None
        tb_service = re.search(r"^DEVTYPE=thunderbolt_service$", probe.read(f"{path}/device/uevent") or "",
                               re.M) is not None
        subsystem, dev = None, f"{path}/device"
        if tb_service:
            # Networking over a Thunderbolt cable to another computer: a service of the Thunderbolt
            # link, not an adapter. Its ids are the service's key and protocol ("network", 1).
            bus = "thunderbolt"
            vendor = _strip(probe.read(f"{path}/device/key"))
            device = _strip(probe.read(f"{path}/device/prtcid"))
        elif modem and probe.exists(f"{path}/device/../../vendor"):
            # A PCIe modem's interface hangs off its wwan device, two levels below the PCI function.
            bus = "pci"
            vendor = pci_id(probe.read(f"{path}/device/../../vendor"))
            device = pci_id(probe.read(f"{path}/device/../../device"))
            dev = f"{path}/device/../.."
            subsystem = _subsystem(probe, dev)
        elif probe.exists(f"{path}/device/vendor"):
            bus = "pci"
            vendor = pci_id(probe.read(f"{path}/device/vendor"))
            device = pci_id(probe.read(f"{path}/device/device"))
            subsystem = _subsystem(probe, f"{path}/device")
        else:
            bus = "usb"
            vendor = _strip(probe.read(f"{path}/device/../idVendor"))
            device = _strip(probe.read(f"{path}/device/../idProduct"))
        state = unlock = None
        if modem:
            mm = probe.run("mmcli-modem")
            firmware, ethtool_read = modem_revision(mm), False
            state, unlock = modem_state(mm), fcc_unlock(probe, vendor, device)
        else:
            firmware, ethtool_read = _firmware(probe, iface)
        driver = _driver(probe, iface)
        missing = _missing_firmware(probe, iface) if driver == "r8152" and ethtool_read and not firmware else None
        nics.append(Nic(name=iface, kind="wwan" if modem else "wifi" if wireless else "wired", bus=bus,
                        vendor_id=vendor.lower() if vendor else None,
                        device_id=device.lower() if device else None,
                        driver=driver,
                        state=_strip(probe.read(f"{path}/operstate")),
                        speed_mbps=_speed(probe, iface),
                        wifi=_wifi(probe, iface) if wireless else None,
                        firmware=firmware, ethtool_read=ethtool_read, subsystem_id=subsystem,
                        modem_state=state, fcc_unlock=unlock, model=_model(probe, bus, dev, vendor),
                        missing_firmware=missing))
    return nics
