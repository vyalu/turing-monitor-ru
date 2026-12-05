//! Удары музыки для анимации «Импульсы» (порт sensors/audio_pulse.py).
//! Пиковый уровень звука Windows 50 раз в секунду → резкие подъёмы = удары.

use std::collections::VecDeque;
use std::sync::{Arc, Mutex};
use std::time::Instant;

pub const LIFE: f32 = 1.6;
const MIN_GAP: f64 = 0.22;
#[cfg(windows)]
const IDLE_STOP: f64 = 5.0;

#[derive(Default)]
pub struct BeatDetector {
    fast: f64,
    slow: f64,
    pub level: f64,
    last_beat: f64,
    started: bool,
}

impl BeatDetector {
    pub fn new() -> Self {
        BeatDetector { last_beat: -1e9, ..Default::default() }
    }

    /// Новый замер; возвращает силу удара 0.3…1.
    pub fn feed(&mut self, peak: f64, now: f64, dt: f64) -> Option<f64> {
        let peak = peak.clamp(0.0, 1.0);
        if !self.started {
            self.fast = peak;
            self.slow = peak;
            self.started = true;
        }
        self.fast += (peak - self.fast) * (dt / 0.03).min(1.0);
        self.slow += (peak - self.slow) * (dt / 1.2).min(1.0);
        let k = dt / if peak > self.level { 0.05 } else { 0.35 };
        self.level += (peak - self.level) * k.min(1.0);
        if self.fast > self.slow * 1.3 + 0.02 && self.fast > 0.04 && now - self.last_beat >= MIN_GAP {
            self.last_beat = now;
            let s = (self.fast - self.slow) / self.slow.max(0.05);
            return Some(s.clamp(0.3, 1.0));
        }
        None
    }
}

struct State {
    beats: VecDeque<(f64, f64)>,
    det: BeatDetector,
    available: bool,
    used: f64,
    running: bool,
}

#[derive(Clone)]
pub struct AudioPulse {
    st: Arc<Mutex<State>>,
    clock: Instant,
}

impl Default for AudioPulse {
    fn default() -> Self {
        Self::new()
    }
}

impl AudioPulse {
    pub fn new() -> Self {
        AudioPulse {
            st: Arc::new(Mutex::new(State { beats: VecDeque::new(), det: BeatDetector::new(), available: cfg!(windows),
                                            used: 0.0, running: false })),
            clock: Instant::now(),
        }
    }

    fn now(&self) -> f64 {
        self.clock.elapsed().as_secs_f64()
    }

    /// [(возраст удара, сила)…] за последние LIFE секунд и плавный уровень 0…1.
    pub fn snapshot(&self) -> (Vec<(f32, f32)>, f32) {
        let now = self.now();
        let start = {
            let mut s = self.st.lock().unwrap();
            s.used = now;
            let start = s.available && !s.running;
            if start {
                s.running = true;
            }
            start
        };
        if start {
            self.spawn();
        }
        let s = self.st.lock().unwrap();
        if !s.available {
            // запасной ровный темп ~120 ударов в минуту
            let beat = 0.5;
            let k = (now / beat).floor() as i64;
            let v = (0..4).map(|i| ((now - (k - i) as f64 * beat) as f32, 0.6)).filter(|(a, _)| *a < LIFE).collect();
            return (v, 0.35);
        }
        let v = s.beats.iter().map(|(t, st)| ((now - t) as f32, *st as f32)).filter(|(a, _)| *a < LIFE).collect();
        (v, s.det.level as f32)
    }

    #[cfg(not(windows))]
    fn spawn(&self) {}

    #[cfg(windows)]
    fn spawn(&self) {
        let me = self.clone();
        std::thread::Builder::new().name("audio-pulse".into()).spawn(move || me.run()).ok();
    }

    #[cfg(windows)]
    fn run(&self) {
        use windows::Win32::Media::Audio::Endpoints::IAudioMeterInformation;
        use windows::Win32::Media::Audio::*;
        use windows::Win32::System::Com::*;
        let meter = || -> anyhow::Result<IAudioMeterInformation> {
            unsafe {
                let _ = CoInitializeEx(None, COINIT_MULTITHREADED);
                let en: IMMDeviceEnumerator = CoCreateInstance(&MMDeviceEnumerator, None, CLSCTX_ALL)?;
                let dev = en.GetDefaultAudioEndpoint(eRender, eMultimedia)?;
                Ok(dev.Activate(CLSCTX_ALL, None)?)
            }
        };
        let mut m = match meter() {
            Ok(m) => m,
            Err(e) => {
                log::warn!("Импульсы: уровень звука недоступен ({e}) — ровный темп");
                let mut s = self.st.lock().unwrap();
                s.available = false;
                s.running = false;
                return;
            }
        };
        log::info!("Импульсы: слушаю уровень звука");
        let mut last = self.now();
        let mut fails = 0;
        loop {
            std::thread::sleep(std::time::Duration::from_millis(20));
            let now = self.now();
            {
                let mut s = self.st.lock().unwrap();
                if now - s.used > IDLE_STOP {
                    s.running = false;
                    break;
                }
            }
            match unsafe { m.GetPeakValue() } {
                Ok(peak) => {
                    fails = 0;
                    let mut s = self.st.lock().unwrap();
                    if let Some(st) = s.det.feed(peak as f64, now, now - last) {
                        s.beats.push_back((now, st));
                        while s.beats.len() > 16 {
                            s.beats.pop_front();
                        }
                    }
                    last = now;
                }
                Err(_) => {
                    fails += 1;
                    if fails > 25 {
                        if let Ok(n) = meter() {
                            m = n;
                        }
                        fails = 0;
                    }
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn follows_kick_like_python() {
        let mut d = BeatDetector::new();
        let mut beats = vec![];
        for i in 0..300 {
            let t = i as f64 / 50.0;
            let peak = 0.25 + 0.6 * (-(t % 0.5) * 12.0).exp();
            if d.feed(peak, t, 0.02).is_some() {
                beats.push((t * 100.0).round() / 100.0);
            }
        }
        let late: Vec<f64> = beats.into_iter().filter(|b| *b >= 2.0).collect();
        assert_eq!(late, vec![2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0, 5.5]);
        let mut d2 = BeatDetector::new();
        assert!((1..300).all(|i| d2.feed(0.3, i as f64 / 50.0, 0.02).is_none()));
    }
}
