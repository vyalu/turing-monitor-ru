"""Удары музыки для анимации «Импульсы» вокруг пластинки.

Windows отдаёт пиковый уровень того, что сейчас звучит (та же полоска, что прыгает в микшере
громкости). 50 раз в секунду читаем его, сглаживаем и ищем резкие подъёмы — это удары (бочка,
акценты). Каждый удар запускает кольцо, которое плавно расходится от пластинки.

Поток работает, только пока анимация на экране: если его 5 с никто не спрашивает, он засыпает.
Если уровень прочитать нельзя (не Windows, нет звукового устройства), импульсы идут в ровном
темпе ~120 ударов в минуту, чтобы анимация всё равно жила.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from collections import deque

log = logging.getLogger(__name__)

RATE = 50.0          # замеров в секунду
LIFE = 1.6           # секунд живёт одно кольцо
MIN_GAP = 0.22       # не чаще ~4,5 ударов в секунду
IDLE_STOP = 5.0      # поток засыпает, если анимацию не спрашивали столько секунд


class BeatDetector:
    """Удары по пиковому уровню: быстрая огибающая заметно выше медленной — удар."""

    def __init__(self) -> None:
        self.fast = 0.0
        self.slow = 0.0
        self.level = 0.0
        self.last_beat = -1e9
        self._started = False

    def feed(self, peak: float, now: float, dt: float) -> float | None:
        """Новый замер; возвращает силу удара 0.3…1 или None."""
        peak = max(0.0, min(1.0, float(peak)))
        if not self._started:  # первый замер — без ложного «удара» от тишины к звуку
            self.fast = self.slow = peak
            self._started = True
        self.fast += (peak - self.fast) * min(1.0, dt / 0.03)
        self.slow += (peak - self.slow) * min(1.0, dt / 1.2)
        # плавный уровень для «дыхания» кольца: быстро вверх, медленно вниз
        k = dt / (0.05 if peak > self.level else 0.35)
        self.level += (peak - self.level) * min(1.0, k)
        if (self.fast > self.slow * 1.3 + 0.02 and self.fast > 0.04 and now - self.last_beat >= MIN_GAP):
            self.last_beat = now
            strength = (self.fast - self.slow) / max(self.slow, 0.05)
            return max(0.3, min(1.0, strength))
        return None


class AudioPulse:
    def __init__(self) -> None:
        self.beats: deque[tuple[float, float]] = deque(maxlen=16)
        self.det = BeatDetector()
        self.available = os.name == "nt"
        self._used = 0.0
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    # ---- для движка
    def snapshot(self) -> tuple[list[tuple[float, float]], float]:
        """[(возраст удара, сила)…] за последние LIFE секунд и плавный уровень 0…1."""
        now = time.monotonic()
        self._used = now
        self._ensure()
        with self._lock:
            if not self.available:  # запасной ровный темп
                beat = 0.5
                k = int(now / beat)
                return [(now - i * beat, 0.6) for i in range(k, k - 4, -1) if now - i * beat < LIFE], 0.35
            pulses = [(now - t, s) for t, s in self.beats if now - t < LIFE]
            return pulses, self.det.level

    def _ensure(self) -> None:
        if not self.available or (self._thread is not None and self._thread.is_alive()):
            return
        self._thread = threading.Thread(target=self._run, name="audio-pulse", daemon=True)
        self._thread.start()

    # ---- поток замеров
    def _meter(self):
        import comtypes
        from comtypes import CLSCTX_ALL
        from ctypes import POINTER, cast
        from pycaw.pycaw import AudioUtilities, IAudioMeterInformation

        comtypes.CoInitialize()
        dev = AudioUtilities.GetSpeakers()
        imm = getattr(dev, "_dev", dev)  # новые версии pycaw оборачивают устройство
        iface = imm.Activate(IAudioMeterInformation._iid_, CLSCTX_ALL, None)
        return cast(iface, POINTER(IAudioMeterInformation))

    def _run(self) -> None:
        try:
            meter = self._meter()
        except Exception as e:  # noqa: BLE001
            log.warning("Импульсы: уровень звука недоступен (%s) — ровный темп", e)
            with self._lock:
                self.available = False
            return
        log.info("Импульсы: слушаю уровень звука")
        last = time.monotonic()
        fails = 0
        while time.monotonic() - self._used < IDLE_STOP:
            time.sleep(1 / RATE)
            now = time.monotonic()
            try:
                peak = meter.GetPeakValue()
                fails = 0
            except Exception:  # noqa: BLE001 - устройство сменилось — берём заново
                fails += 1
                if fails > 25:
                    try:
                        meter = self._meter()
                    except Exception:  # noqa: BLE001
                        time.sleep(1)
                    fails = 0
                continue
            with self._lock:
                s = self.det.feed(peak, now, now - last)
                if s is not None:
                    self.beats.append((now, s))
            last = now
