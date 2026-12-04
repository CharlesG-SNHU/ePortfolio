"""Status line sent to the temperature server over the serial port.

The first three fields match the original thermostat (state, temperature,
setpoint) so an existing server parser still works. New fields are added
at the end:

    mode,temp_f,setpoint_f,demand,equipment,hold,fault
    heat,70.4,72,85,RUN,1,0

When the sensor has faulted, the temperature is reported as "nan".
"""

from .controller import ControlOutput
from .settings import Mode


def format_status(mode: Mode, temp_f: float | None, temp_valid: bool,
                  setpoint_f: float, out: ControlOutput, hold: bool) -> str:
    temp_text = f"{temp_f:.1f}" if temp_valid and temp_f is not None else "nan"
    return (f"{mode.value},{temp_text},{setpoint_f:.0f},{out.demand:.0f},"
            f"{out.equipment},{int(hold)},{int(out.sensor_fault)}\n")
