"""Главный цикл: датчики -> отрисовка темы -> экран."""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Callable

from PIL import Image

from .config import Settings
from .device.base import Display, DisplayError, FrameSender, Orientation
from .device.turing_a import TuringRevA
from .sensors.hub import SensorHub
from .sensors.lhm import LhmProvider
from .sensors.system import SystemProvider
from .sensors.volume import VolumeProvider
from .sensors.weather import WeatherProvider
from .theme.model import Theme
from .theme.render import MARQUEE_FPS, Renderer
from . import themes as theme_lib

log = logging.getLogger(__name__)

FrameCallback = Callable[[Image.Image], None]


class Engine:
    RECONNECT_EVERY = 3.0

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.hub = SensorHub()
        self.hub.custom = settings.custom_values()
        self.theme: Theme = theme_lib.load(settings.theme)
        self.renderer = Renderer(self.theme, self.scale_for(self.theme))
        self._blocks_cache: tuple[int, list] | None = None
        self._shutdown_guard = threading.Lock()
        self._shut_down = False
        self._settled = False   # была ли уже повторная инициализация после запуска/сна
        self._reinit_at = 0.0
        self.active_id = settings.theme   # тема на экране (может отличаться от выбранной — автосмена)
        self.theme_reason = ""
        self._previewing = False
        self._manual_until = 0.0
        self._in_game = False
        self._fps_seen_since = 0.0
        self._fps_last = 0.0
        self.hidden_skip: set[str] = set()
        from .sensors.audio_pulse import AudioPulse

        self.pulse = AudioPulse()  # удары музыки для анимации «Импульсы»
        self.id_scales: dict[str, float] = {}  # элемент -> размер его блока («Блоки и размеры…»)
        self.hide_fps = False
        self._update_hidden(True)
        self._shut_down = False
        self.display: Display = TuringRevA(settings.port, settings.chunk)
        self.sender = self._make_sender()
        self.on_frame: FrameCallback | None = None
        self.on_status: Callable[[str], None] | None = None

        self.status = "Запуск…"
        self.connected = False
        self.paused = False          # «Выключить экран» в программе
        self.monitor_off = False     # мониторы ПК погасли (простой/блокировка)
        self._applied_brightness: int | None = None
        self.last_frame: Image.Image | None = None
        self.last_send_ms = 0.0

        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._need_setup = True
        self._next_connect = 0.0
        self._sleeping = False
        self.weather: WeatherProvider | None = None
        self.lhm: LhmProvider | None = None
        self.system: SystemProvider | None = None
        self.fps = None
        self.media = None
        self.ui_ready = False
        from .theme.smooth import Smoother

        self.smoother = Smoother()
        from .overlay import OverheatWatch

        self.overheat = OverheatWatch()
        self.on_alert: Callable[[str], None] | None = None
        self._t_start = time.monotonic()
        self._last_alert_notify = -1e9

    # ---- жизненный цикл ----
    def start(self) -> None:
        s = self.settings
        self.system = SystemProvider(s.net_iface, s.disk)
        self.hub.add(self.system)
        self.lhm = LhmProvider(s.sensor_overrides, s.disk_index)
        # LibreHardwareMonitor открывается секунду-другую (опрос дисков, видеокарты) — в фоне,
        # чтобы окно и мини-экран появлялись сразу; датчики CPU/GPU подключатся чуть позже
        lhm = self.lhm
        lhm.available = False
        lhm.status = "запускается…"
        self.hub.providers.append(lhm)

        def open_lhm() -> None:
            try:
                lhm.start()
                log.info("LibreHardwareMonitor: датчиков %d. %s", len(lhm.sensors()), lhm.status)
            except Exception as e:  # noqa: BLE001
                lhm.available = False
                lhm.status = str(e)
                log.warning("Источник %s недоступен: %s", lhm.name, e)
            self.hub.request_now()
        threading.Thread(target=open_lhm, name="lhm-open", daemon=True).start()
        self.hub.add(VolumeProvider())
        if s.fps_enabled:
            from .sensors.fps import FpsProvider

            self.fps = FpsProvider()
            self.hub.add(self.fps)
        if s.media_enabled:
            self.media = self._make_media()
            self.hub.add(self.media)
        from .sensors.weather import City

        cached = City(s.auto_city, s.auto_lat, s.auto_lon) if s.auto_lat is not None else None

        def located(c: City) -> None:
            s.auto_city, s.auto_lat, s.auto_lon = c.name, c.lat, c.lon
            try:
                s.save()
            except OSError:
                pass
        self.weather = WeatherProvider(s.lat, s.lon, s.city, s.weather_auto, cached, located)
        self.hub.add(self.weather)
        self.hub.start_sampling(lambda: max(0.5, float(self.theme.refresh or 1.0)), self._wake.set)
        self._thread = threading.Thread(target=self._run, name="engine", daemon=True)
        self._thread.start()

    def stop(self, screen_off: bool = True) -> None:  # noqa: D401
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=5)
        with self._lock:
            if self.display.is_open and screen_off:
                try:
                    self.display.screen_off()
                except DisplayError:
                    pass
            self.display.close()
        self.hub.stop()

    def shutdown_now(self) -> None:
        """Быстро погасить экран: выключение/перезагрузка Windows.

        Система даёт программам всего несколько секунд, поэтому без ожидания
        рабочего потока: перехватываем порт и сразу шлём «выключить».
        """
        with self._shutdown_guard:  # зовут и окно, и «сторож» выключения — гасим один раз
            if self._shut_down:
                return
            self._shut_down = True
        self._stop.set()
        self._wake.set()
        # ждём, пока досылается текущий кадр: «выключить» посреди картинки экран принял бы за пиксели
        got = self._lock.acquire(timeout=4)
        try:
            if self.display.is_open:
                try:
                    self.display.screen_off()
                except DisplayError:
                    pass
            self.display.close()
        finally:
            if got:
                self._lock.release()
        log.info("Экран выключен: завершение работы Windows")
        try:
            self.hub.stop()  # в том числе PresentMon
        except Exception:  # noqa: BLE001
            pass

    def suspend(self) -> None:
        """Сон/гибернация: погасить экран, но не останавливать программу."""
        with self._lock:
            self._sleeping = True
            if self.display.is_open:
                try:
                    self.display.screen_off()
                except DisplayError:
                    pass
            self.display.close()
            self.connected = False
        log.info("Экран выключен: компьютер уходит в сон")

    def resume(self) -> None:
        with self._lock:
            self._sleeping = False
            self._need_setup = True
            self._settled = False  # после сна — снова с повторной инициализацией
            self._next_connect = time.monotonic() + 2  # USB после сна поднимается не сразу
        self._wake.set()
        log.info("Пробуждение: переподключение к экрану")

    # ---- масштаб текста ----
    def _scale_key(self, theme: Theme) -> str:
        if theme.folder is None:
            return self.settings.theme
        try:
            return theme_lib.id_of(theme.folder)
        except Exception:  # noqa: BLE001
            return self.settings.theme

    def scale_for(self, theme: Theme) -> tuple[float, float]:
        """(подписи, показатели). Раньше был один общий ползунок — его значение берётся для обоих."""
        key = self._scale_key(theme)
        labels = float(self.settings.text_scales.get(key, 1.0))
        values = float(self.settings.value_scales.get(key, labels))
        return labels, values

    # ---- скрытые блоки темы ----
    def theme_blocks(self) -> list:
        """Блоки текущей темы (для галочек «Показывать на экране»)."""
        from .theme.blocks import blocks_for

        t = self.theme
        if self._blocks_cache is None or self._blocks_cache[0] != id(t):
            try:
                self._blocks_cache = (id(t), blocks_for(t))
            except Exception:  # noqa: BLE001
                log.exception("Блоки темы")
                self._blocks_cache = (id(t), [])
        return self._blocks_cache[1]

    def hidden_blocks(self) -> set[str]:
        return set(self.settings.hidden_blocks.get(self._scale_key(self.theme), []))

    def _update_hidden(self, apply: bool) -> None:
        from .theme.blocks import hidden_ids

        keys = self.hidden_blocks() if apply else set()
        self.hidden_skip = hidden_ids(self.theme_blocks(), keys) if keys else set()
        sizes = self.block_scales() if apply else {}
        self.id_scales = {i: f for b in self.theme_blocks() if (f := sizes.get(b.key, 1.0)) != 1.0 for i in b.ids}
        self.hide_fps = "fps" in keys  # FPS скрыт — в игре блок на его месте остаётся как обычно

    def block_scales(self) -> dict[str, float]:
        return dict(self.settings.block_scales.get(self._scale_key(self.theme), {}))

    def set_block_scale(self, block: str, factor: float) -> None:
        """Размер одного блока («Часы» меньше, «Процессор» крупнее) — поверх общих ползунков."""
        with self._lock:
            key = self._scale_key(self.theme)
            cur = self.block_scales()
            if abs(factor - 1.0) < 0.001:
                cur.pop(block, None)
            else:
                cur[block] = round(factor, 2)
            if cur:
                self.settings.block_scales[key] = cur
            else:
                self.settings.block_scales.pop(key, None)
            self._update_hidden(True)
            self.sender.invalidate()
        self._wake.set()

    def set_block_hidden(self, block: str, hidden: bool) -> None:
        with self._lock:
            key = self._scale_key(self.theme)
            cur = self.hidden_blocks()
            if hidden:
                cur.add(block)
            else:
                cur.discard(block)
            if cur:
                self.settings.hidden_blocks[key] = sorted(cur)
            else:
                self.settings.hidden_blocks.pop(key, None)
            self._update_hidden(True)
            self.sender.invalidate()
        self._wake.set()

    def set_scales(self, labels: float, values: float) -> None:
        with self._lock:
            key = self._scale_key(self.theme)
            if abs(labels - 1.0) < 0.001 and abs(values - 1.0) < 0.001:
                self.settings.text_scales.pop(key, None)
                self.settings.value_scales.pop(key, None)
            else:
                self.settings.text_scales[key] = round(labels, 2)
                self.settings.value_scales[key] = round(values, 2)
            self.renderer.label_scale, self.renderer.value_scale = labels, values
        self._wake.set()

    # ---- команды из интерфейса ----
    def set_theme(self, theme_id: str | Theme) -> None:
        if isinstance(theme_id, str):
            # выбрали тему вручную — показываем её, автосмена продолжится через минуту
            self._manual_until = time.monotonic() + self.MANUAL_HOLD
        self._activate(theme_id, save=True)

    MANUAL_HOLD = 60.0

    def _activate(self, theme_id: str | Theme, save: bool = False) -> None:
        with self._lock:
            if isinstance(theme_id, Theme):
                theme = theme_id
                self._previewing = True
            else:
                theme = theme_lib.load(theme_id)
                if save:
                    self.settings.theme = theme_id
                self.active_id = theme_id
                self._previewing = False
            orient_changed = theme.landscape != self.theme.landscape
            self.theme = theme
            self.renderer = Renderer(theme, self.scale_for(theme))
            # в предпросмотре из редактора показываем все элементы, иначе — без скрытых блоков
            self._update_hidden(not isinstance(theme_id, Theme))
            if not isinstance(theme_id, Theme) or orient_changed:
                # правка в редакторе меняет пару элементов — их и отправим, без полной перерисовки экрана
                self.sender.invalidate()
            if orient_changed:
                self._need_setup = True
        self._wake.set()

    def preview_theme(self, theme: Theme | None) -> None:
        """Временно показать тему из редактора (None — вернуть выбранную)."""
        if theme is not None:
            self._activate(theme)
        else:
            self._previewing = False
            self._activate(self.desired_theme()[0])

    # ---- автоматическая смена тем ----
    @staticmethod
    def _in_window(frm: str, to: str, now: time.struct_time | None = None) -> bool:
        now = now or time.localtime()
        cur = now.tm_hour * 60 + now.tm_min

        def mins(hm: str) -> int:
            try:
                h, m = hm.split(":")
                return int(h) % 24 * 60 + int(m) % 60
            except ValueError:
                return 0
        a, b = mins(frm), mins(to)
        if a == b:
            return False
        return (a <= cur < b) if a < b else (cur >= a or cur < b)

    def _game_active(self, values: dict, now: float) -> bool:
        """Идёт игра: FPS держится 3 с; закончилась — FPS нет 10 с (свернули игру на миг — не мигаем)."""
        has = values.get("fps.value") not in (None, "")
        if has:
            self._fps_seen_since = self._fps_seen_since or now
            self._fps_last = now
        else:
            self._fps_seen_since = 0.0
        if self._in_game:
            if not has and now - self._fps_last > 10:
                self._in_game = False
        elif has and now - self._fps_seen_since >= 3:
            self._in_game = True
        return self._in_game

    def _exists(self, tid: str) -> bool:
        try:
            return bool(tid) and theme_lib.exists(tid)
        except Exception:  # noqa: BLE001
            return False

    def desired_theme(self, values: dict | None = None, now: float | None = None) -> tuple[str, str]:
        """(тема, причина) — какую тему сейчас показывать."""
        s = self.settings
        now = time.monotonic() if now is None else now
        values = values if values is not None else self.hub.values
        game = self._game_active(values, now)
        if s.game_theme_enabled and game and self._exists(s.game_theme):
            return s.game_theme, "игра"
        if now < self._manual_until:
            return s.theme, "выбрана вручную"
        if s.night_theme_enabled and self._exists(s.night_theme) and self._in_window(
                s.night_theme_from, s.night_theme_to):
            return s.night_theme, "ночь"
        if s.rotate_enabled:
            lst = [t for t in s.rotate_themes if self._exists(t)]
            if len(lst) >= 2:
                period = max(3, int(s.rotate_seconds or 15))
                return lst[int(time.time() // period) % len(lst)], "по очереди"
        return s.theme, ""

    def _auto_theme(self, values: dict) -> None:
        if self._previewing:
            return
        tid, why = self.desired_theme(values)
        self.theme_reason = why
        if tid != self.active_id:
            try:
                self._activate(tid)
                log.info("Тема: %s (%s)", tid, why or "выбранная")
            except Exception as e:  # noqa: BLE001
                log.warning("Не удалось переключить тему на %s: %s", tid, e)
                self.active_id = tid  # не пытаться каждый кадр

    @property
    def blank(self) -> bool:
        return self.paused or self.monitor_off

    def is_night(self, now: time.struct_time | None = None) -> bool:
        s = self.settings
        if not s.night_enabled:
            return False
        now = now or time.localtime()
        cur = now.tm_hour * 60 + now.tm_min

        def mins(hm: str) -> int:
            try:
                h, m = hm.split(":")
                return int(h) % 24 * 60 + int(m) % 60
            except ValueError:
                return 0
        a, b = mins(s.night_from), mins(s.night_to)
        return (a <= cur < b) if a <= b else (cur >= a or cur < b)

    def effective_brightness(self) -> int:
        s = self.settings
        return int(s.night_brightness if self.is_night() else s.brightness)

    def _apply_brightness(self, force: bool = False) -> None:
        """Под замком: выставить яркость, если она изменилась (в т.ч. по ночному режиму)."""
        b = self.effective_brightness()
        if self.display.is_open and (force or b != self._applied_brightness):
            try:
                self.display.set_brightness(b)
                self._applied_brightness = b
            except DisplayError as e:
                self._lost(e)

    def set_brightness(self, percent: int) -> None:
        self.settings.brightness = percent
        with self._lock:
            self._apply_brightness()

    def refresh_brightness(self) -> None:
        with self._lock:
            self._apply_brightness()

    def set_monitor_off(self, off: bool) -> None:
        if off == self.monitor_off or not self.settings.follow_monitor:
            if not off:
                self.monitor_off = False
            return
        log.info("Мониторы %s — мини-экран %s", "погасли" if off else "включились",
                 "гаснет" if off else "включается")
        self.monitor_off = off
        self._apply_blank()

    def _apply_blank(self) -> None:
        with self._lock:
            if self.display.is_open:
                try:
                    if self.blank:
                        self.display.screen_off()
                    else:
                        self.display.screen_on()
                        self.sender.invalidate()
                except DisplayError as e:
                    self._lost(e)
        self._wake.set()

    def set_flip(self, flip: bool) -> None:
        self.settings.flip = flip
        with self._lock:
            self._need_setup = True
        self._wake.set()

    def set_paused(self, paused: bool) -> None:
        self.paused = paused
        self._apply_blank()

    REINIT_AFTER = 4.0

    def _make_sender(self) -> FrameSender:
        fs = FrameSender(self.display)
        fs.abort = lambda: self._shut_down
        return fs

    def _check_reinit(self) -> None:
        """Под замком: повторная инициализация экрана после первого подключения."""
        if self._reinit_at and time.monotonic() >= self._reinit_at and not self.blank:
            self._reinit_at = 0.0
            log.info("Повторная инициализация экрана (после запуска или сна)")
            self.display.close()
            self.display = TuringRevA(self.settings.port, self.settings.chunk)
            self.sender = self._make_sender()
            self.connected = False
            self._need_setup = True
            self._next_connect = time.monotonic() + 0.5

    def reconnect(self, port: str | None = None) -> None:
        with self._lock:
            if port is not None:
                self.settings.port = port
            self.display.close()
            self.display = TuringRevA(self.settings.port, self.settings.chunk)
            self.sender = self._make_sender()
            self.connected = False
            self._need_setup = True
            self._next_connect = 0
        self._wake.set()

    def update_weather_location(self) -> None:
        if self.weather:
            s = self.settings
            self.weather.lat, self.weather.lon, self.weather.city = s.lat, s.lon, s.city
            self.weather.auto = s.weather_auto
            self.weather.refresh_now()

    def update_system_options(self) -> None:
        s = self.settings
        if self.system:
            self.system.net_iface = s.net_iface
            if s.disk:
                self.system.disk = s.disk
        if self.lhm:
            self.lhm.overrides = dict(s.sensor_overrides)
            self.lhm.disk_index = s.disk_index
        self.hub.custom = s.custom_values()

    # ---- включаемые функции ----
    def _swap_provider(self, attr: str, make) -> None:
        old = getattr(self, attr)
        if old is not None:
            try:
                old.stop()
            except Exception:  # noqa: BLE001
                pass
            if old in self.hub.providers:
                self.hub.providers.remove(old)
            setattr(self, attr, None)
        if make is not None:
            p = make()
            self.hub.add(p)
            setattr(self, attr, p)

    def set_fps_enabled(self, on: bool) -> None:
        self.settings.fps_enabled = on
        from .sensors.fps import FpsProvider

        self._swap_provider("fps", FpsProvider if on else None)

    def set_media_enabled(self, on: bool) -> None:
        self.settings.media_enabled = on
        from .paths import data_dir
        from .sensors.media import MediaProvider

        def make():
            m = self._make_media()
            if self.ui_ready:
                m.ready.set()
            return m
        _ = (data_dir, MediaProvider)
        self._swap_provider("media", make if on else None)

    @staticmethod
    def _make_media():
        """С правами администратора Windows не отдаёт медиа-сеансы — читаем через помощника."""
        import os as _os

        from .paths import data_dir
        from .sensors.lhm import is_admin

        from .sensors.browser_media import MediaMux

        if _os.name == "nt" and is_admin():
            from .sensors.media_helper import HelperMediaProvider

            inner = HelperMediaProvider(data_dir())
        else:
            from .sensors.media import MediaProvider

            inner = MediaProvider(data_dir() / "covers")
        # + расширение для браузеров, которые не сообщают Windows о треке (Яндекс Браузер)
        return MediaMux(inner, data_dir() / "covers")

    def mark_ui_ready(self) -> None:
        self.ui_ready = True
        if self.media is not None:
            self.media.ready.set()

    # ---- вставки поверх темы ----
    def _watch_alerts(self, values: dict) -> bool:
        s = self.settings
        if not s.alert_enabled:
            self.overheat.active.clear()
            return False
        w = self.overheat
        w.cpu_limit, w.gpu_limit, w.seconds = float(s.alert_cpu), float(s.alert_gpu), float(s.alert_seconds)
        started = w.update(values)
        values.update(w.values())
        if started and s.alert_notify and self.on_alert and time.monotonic() - self._last_alert_notify > 300:
            self._last_alert_notify = time.monotonic()
            try:
                self.on_alert(w.text)
            except Exception:  # noqa: BLE001
                pass
        return bool(w.active) and s.alert_blink

    # ---- режим плеера ----
    def _player_page(self, values: dict) -> str:
        """Какую страницу темы показывать: «main» или «player»."""
        s = self.settings
        if not (s.player_mode and s.media_enabled and self.media is not None):
            self._player_since = None
            return "main"
        if values.get("fps.value") is not None and not s.player_in_game:
            return "main"  # в игре важнее FPS
        t = self.theme
        if t.player is None and any(w.get("type") in ("cover", "vinyl") for w in t.widgets):
            return "main"  # тема сама по себе плеер — переключать незачем
        now = time.monotonic()
        playing = bool(values.get("media.title")) and bool(values.get("media.playing"))
        if playing:
            self._player_last_play = now
            return "player"
        # пауза или трек закончился — ещё немного держим плеер, потом возвращаемся к теме
        if values.get("media.title") and now - getattr(self, "_player_last_play", -1e9) < s.player_delay:
            return "player"
        return "main"

    def _player_animated(self, values: dict) -> bool:
        """Интервал кадров для анимации пластинки (0 — анимации нет)."""
        anim = self.settings.vinyl_anim
        if anim not in ("spin", "eq", "glow", "pulse") or not values.get("media.playing"):
            return 0.0
        pg = self.renderer.page_data()
        if not any(w.get("type") == "vinyl" and w.get("visible", True) for w in pg.get("widgets", [])):
            return 0.0
        if anim == "pulse":  # ободок меняется ступенями; 8 раз в секунду — экран успевает (≈300 КБ/с)
            return 1 / 8
        return 1 / 20 if anim == "spin" else 1 / 15

    @property
    def page(self) -> str:
        return self.renderer.page

    def _overlays(self, frame, values: dict):
        from . import overlay

        now = time.monotonic()
        anim = False
        m = self.media
        in_player = self.renderer.page == "player"
        if m is not None and self.settings.media_toast and m.track_changed_at and not in_player:
            age = now - m.track_changed_at
            # трек, который уже играл при запуске программы, «новым» не считаем
            fresh = m.track_changed_at - self._t_start > 6
            if fresh and age < overlay.TOAST_SECONDS and values.get("media.title"):
                frame = overlay.draw_toast(frame, values, age)
                anim = age < 0.6 or age > overlay.TOAST_SECONDS - 0.7
        if self.overheat.active and self.settings.alert_enabled and self.settings.alert_blink:
            frame = overlay.draw_alert(frame, "Перегрев: " + self.overheat.text, now)
            anim = True
        return frame, anim

    # ---- внутреннее ----
    def _set_status(self, text: str) -> None:
        if text != self.status:
            self.status = text
            log.info(text)
            if self.on_status:
                try:
                    self.on_status(text)
                except Exception:  # noqa: BLE001
                    pass

    def _lost(self, e: Exception) -> None:
        self.connected = False
        self._need_setup = True
        self.display.close()
        self._next_connect = time.monotonic() + self.RECONNECT_EVERY
        self._set_status(f"Экран отключён: {e}")

    def _ensure_connected(self) -> None:
        if self._sleeping or self._stop.is_set():
            return
        if self.display.is_open and not self._need_setup:
            return
        if time.monotonic() < self._next_connect:
            return
        try:
            if not self.display.is_open:
                self.display.open()
            d = self.display
            d.screen_on()
            self._apply_brightness(force=True)
            d.set_orientation(Orientation.from_layout(self.theme.landscape, self.settings.flip))
            self.sender.invalidate()
            self._need_setup = False
            self.connected = True
            if not self._settled:
                # сразу после включения ПК (или сна) экран иногда «не слышит» первые команды и остаётся
                # тёмным, хотя порт открыт. Через несколько секунд переподключаемся ещё раз сами —
                # то же, что кнопка «Переподключить»
                self._settled = True
                self._reinit_at = time.monotonic() + self.REINIT_AFTER
            self._set_status(f"Подключено: {getattr(d, 'port', '') or 'экран'}")
            if self.blank:
                d.screen_off()
        except DisplayError as e:
            self.connected = False
            self.display.close()
            self._next_connect = time.monotonic() + self.RECONNECT_EVERY
            self._set_status(str(e))
            # для журнала: раз в 10 минут напоминаем, что экран всё ещё не найден
            now = time.monotonic()
            if now - getattr(self, "_fail_logged", 0.0) > 600:
                if getattr(self, "_fail_logged", 0.0):
                    log.info("Экран всё ещё недоступен, пробую каждые %d с", int(self.RECONNECT_EVERY))
                self._fail_logged = now

    def _run(self) -> None:
        """Рабочий цикл; если в нём что-то сломалось — пишем в журнал и запускаем заново, а не молча
        останавливаемся (экран замер бы до перезапуска программы)."""
        while not self._stop.is_set():
            try:
                self._run_loop()
            except Exception:  # noqa: BLE001
                log.exception("Сбой в рабочем цикле, перезапуск")
                with self._lock:
                    self._need_setup = True
                self._stop.wait(1.0)

    def _run_loop(self) -> None:
        seen = -1
        raw: dict = {}
        history: dict = {}
        alert_busy = False
        while not self._stop.is_set():
            t0 = time.monotonic()
            with self._lock:
                theme, renderer = self.theme, self.renderer
            if self.hub.version != seen:  # датчики опрашиваются в своём потоке — здесь только новые данные
                seen = self.hub.version
                raw, history = self.hub.snapshot()
                self._auto_theme(raw)
                with self._lock:
                    theme, renderer = self.theme, self.renderer
                alert_busy = self._watch_alerts(raw)
                self.smoother.set_target(raw, t0)
            renderer.swaps = self.settings.metric_swaps or {}
            smooth = self.settings.smooth
            values = self.smoother.values(t0) if smooth else raw
            busy = alert_busy
            page, anim_every = "main", 0.0
            try:
                page = self._player_page(values)
                if renderer.page != page:
                    renderer.page = page
                    renderer._bg_key = None
                    self.sender.invalidate()
                if page == "player":
                    anim_every = self._player_animated(values)
                    if anim_every:
                        values = dict(values)
                        values["media.anim"] = self.settings.vinyl_anim
                        if self.settings.vinyl_anim == "pulse":
                            values["media.pulses"], values["media.level"] = self.pulse.snapshot()
                renderer.id_scales = self.id_scales if page == "main" else {}
                skip = None
                if page == "main" and self.hidden_skip:
                    skip = self.hidden_skip
                if page == "main" and self.hide_fps:
                    values = {k: x for k, x in values.items() if not k.startswith("fps.")}
                frame = renderer.render(values, history, skip=skip)
                frame, anim = self._overlays(frame, values)
                busy = busy or anim
            except Exception:  # noqa: BLE001
                log.exception("Ошибка отрисовки")
                frame = Image.new("RGB", theme.size, (0, 0, 0))
            self.last_frame = frame
            if self.on_frame:
                try:
                    self.on_frame(frame)
                except Exception:  # noqa: BLE001
                    pass

            with self._lock:
                self._check_reinit()
                self._ensure_connected()
                if self.connected and not self.blank:
                    self._apply_brightness()  # ночной режим включается/выключается сам
                if self.display.is_open and not self._need_setup and not self.blank:
                    try:
                        if frame.size != (self.display.width, self.display.height):
                            self._need_setup = True
                        else:
                            ts = time.monotonic()
                            self.sender.send(frame)
                            self.last_send_ms = (time.monotonic() - ts) * 1000
                    except DisplayError as e:
                        self._lost(e)

            # следующий кадр: во время плавного перехода и анимаций — чаще, иначе ждём новых данных
            now = time.monotonic()
            wake_at = t0 + 1.0  # новый замер датчиков сам разбудит цикл
            if smooth and not self.smoother.done(now):
                wake_at = min(wake_at, t0 + 1.0 / max(1.0, float(self.settings.anim_fps)))
            if busy:  # мигание рамки, плашка трека
                wake_at = min(wake_at, t0 + 0.25)
            if page == "player" and anim_every:  # анимация пластинки: ровный темп кадров
                wake_at = min(wake_at, t0 + anim_every)
            if getattr(renderer, "animating", False):  # бегущая строка с названием трека
                wake_at = min(wake_at, t0 + 1.0 / MARQUEE_FPS)
            self._precise_timer(wake_at - t0 < 0.15)
            self._wake.wait(max(0.01, wake_at - now))
            self._wake.clear()
        self._precise_timer(False)

    _timer_on = False

    def _precise_timer(self, on: bool) -> None:
        """Во время анимации — точный системный таймер Windows (1 мс вместо 15,6 мс), иначе кадры
        приходят неровно. Включается только на время анимации, чтобы не тратить заряд."""
        if os.name != "nt" or on == self._timer_on:
            return
        try:
            import ctypes

            winmm = ctypes.WinDLL("winmm")
            (winmm.timeBeginPeriod if on else winmm.timeEndPeriod)(1)
            self._timer_on = on
        except (OSError, AttributeError):
            pass
