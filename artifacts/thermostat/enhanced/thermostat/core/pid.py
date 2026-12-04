"""PID controller used to calculate heating or cooling demand (0 to 100 percent).

The class has no hardware dependencies so it can be unit tested anywhere.
The integral term uses conditional integration (anti windup): it stops
accumulating while the output is saturated in the direction the error is
pushing, so the controller does not overshoot after a long recovery.
"""


class Pid:
    def __init__(self, kp: float, ki: float, kd: float,
                 out_min: float = 0.0, out_max: float = 100.0) -> None:
        self.kp = kp
        self.ki = ki
        self.kd = kd
        self.out_min = out_min
        self.out_max = out_max
        self.integral = 0.0
        self._prev_error: float | None = None

    def update(self, error: float, dt: float) -> float:
        """Return the clamped output. Positive error means more output is needed."""
        derivative = 0.0
        if dt > 0 and self._prev_error is not None:
            derivative = (error - self._prev_error) / dt

        candidate = self.integral + error * dt if dt > 0 else self.integral
        output = self.kp * error + self.ki * candidate + self.kd * derivative

        saturated_high = output > self.out_max and error > 0
        saturated_low = output < self.out_min and error < 0
        if not (saturated_high or saturated_low):
            self.integral = candidate

        output = self.kp * error + self.ki * self.integral + self.kd * derivative
        self._prev_error = error
        return max(self.out_min, min(self.out_max, output))

    def reset(self) -> None:
        """Clear all history. Used when the mode changes."""
        self.integral = 0.0
        self._prev_error = None

    def reset_derivative(self) -> None:
        """Forget the previous error so a setpoint step causes no derivative spike."""
        self._prev_error = None
