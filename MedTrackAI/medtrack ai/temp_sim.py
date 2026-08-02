import random, math


def fake_temp(tick: int, condition: str = "normal", base_temp: float = 36.6) -> float:
    # sine drift plus Gaussian noise simulates MLX-style sensor
    slow      = math.sin(tick / 60) * 0.15
    noise     = random.gauss(0, 0.07)
    mlx_noise = random.gauss(0, 0.10)

    if condition == "fever":
        t = base_temp + 1.2 + slow * 0.4 + noise + mlx_noise
    elif condition == "hypothermia":
        t = base_temp - 1.5 + slow * 0.2 + noise + mlx_noise
    else:
        t = base_temp + slow * 0.1 + noise + mlx_noise

    return round(max(35.0, min(42.0, t)), 1)
