# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Hardware detection: turns what the Probe reads into the data model."""
from onspec.detect.battery import detect_batteries
from onspec.detect.smu import read as read_smu
from onspec.detect.cpu import detect_board, detect_cpu, detect_cpu_limits, detect_platform
from onspec.detect.devices import detect_undriven
from onspec.detect.display import detect_displays
from onspec.detect.errors import detect_errors
from onspec.detect.fclk import detect_fclk
from onspec.detect.firmware import detect_firmware
from onspec.detect.gpu import detect_gpus
from onspec.detect.memory import detect_dimm_slots, detect_dimms
from onspec.detect.network import detect_nics
from onspec.detect.parts import detect_parts
from onspec.detect.sensors import detect_sensors, settled
from onspec.detect.sound import detect_sound
from onspec.detect.spd import detect_spds
from onspec.detect.storage import detect_drives
from onspec.detect.thunderbolt import detect_thunderbolt
from onspec.model import Hardware


def detect_all(probe, midi_ids=(), monitor_ids=(), zensmu_tried=None):
    """zensmu_tried(cpu): has ZenSMU been tried on this processor (ProfileSet.zensmu_tried)? Without
    it ZenSMU isn't run."""
    cpu = detect_cpu(probe)
    sensors = detect_sensors(probe)
    busy = None
    fclk_mhz, amd_limits, smu = read_smu(probe, cpu, tried=bool(zensmu_tried and zensmu_tried(cpu)))
    if probe.live:                    # a saved snapshot can't cool down
        sensors, busy = settled(probe, sensors)
    return Hardware(cpu=cpu, board=detect_board(probe),
                    platform=detect_platform(probe), dimms=detect_dimms(probe),
                    spds=detect_spds(probe), gpus=detect_gpus(probe),
                    drives=detect_drives(probe), nics=detect_nics(probe),
                    displays=detect_displays(probe, monitor_ids), sensors=sensors,
                    fclk_mhz=fclk_mhz, cpu_limits=amd_limits if smu else detect_cpu_limits(probe, cpu), smu=smu,
                    dimm_slots=detect_dimm_slots(probe), errors=detect_errors(probe),
                    undriven=detect_undriven(probe), sound=detect_sound(probe), firmware=detect_firmware(probe, midi_ids),
                    thunderbolt=detect_thunderbolt(probe), batteries=detect_batteries(probe),
                    parts=detect_parts(probe), cpu_busy_cores=busy)
