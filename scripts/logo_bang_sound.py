# logo_bang_sound.py — звук к ролику logo_bang, если своей музыки нет: нарастание -> удар с басом -> пульс и
# россыпь щипков в полёте -> аккорд на надписи. Синтез на numpy без scipy: scipy плагин больше нигде не требует,
# поэтому фильтры здесь — частотная характеристика Баттерворта, наложенная в спектре.
#
# Точки звука поставлены на ролик 10 с с ударом на 2,5 с, как сцена (logo_bang.html), и растягиваются тем же
# отображением времени: до удара — своим масштабом, после удара — своим.
import wave

import numpy as np

SR = 48000


def write_sound(path, duration, boom, seed=520):
    n = int(SR * duration)
    t = np.arange(n) / SR
    rng = np.random.default_rng(seed)
    k_after = (duration - boom) / 7.5
    at = lambda x: x * boom / 2.5 if x < 2.5 else boom + (x - 2.5) * k_after   # исходные секунды -> ролика
    L, R = np.zeros(n), np.zeros(n)

    def add(sig, start, pan=0.0, gain=1.0):
        i = int(start * SR)
        sig = sig[: max(0, n - i)]
        gl, gr = np.cos((pan + 1) * np.pi / 4), np.sin((pan + 1) * np.pi / 4)
        L[i:i + len(sig)] += sig * gain * gl * 1.414
        R[i:i + len(sig)] += sig * gain * gr * 1.414

    def shape(x, lo=None, hi=None):
        f = np.fft.rfftfreq(len(x), 1 / SR)
        h = np.ones_like(f)
        if hi:
            h /= np.sqrt(1 + (f / hi) ** 4)
        if lo:
            h /= np.sqrt(1 + (lo / np.maximum(f, 1e-3)) ** 4)
        return np.fft.irfft(np.fft.rfft(x) * h, len(x))

    hz = lambda note: 440 * 2 ** ((note - 69) / 12)

    # 1. Нарастание: шум с поднимающимся фильтром и гул на ре.
    seg = t[t < boom]
    noise = rng.standard_normal(len(seg))
    riser = np.zeros(len(seg))
    for k, (a, b) in enumerate([(200, 800), (600, 2000), (1500, 5000), (3000, 9000)]):
        riser += shape(noise, a, b) * np.clip(seg / boom * 4 - k, 0, 1)
    riser *= (seg / boom) ** 2.5 * 0.5
    drone = ((np.sin(2 * np.pi * hz(38) * seg) + 0.4 * np.sin(2 * np.pi * hz(50) * seg)) * (0.15 + 0.35 * seg / boom)
             * (1 + 0.3 * np.sin(2 * np.pi * 6 * seg * seg / boom)))
    add((riser + drone * 0.6) * np.clip((boom - seg) / 0.04, 0, 1), 0)    # короткая тишина перед ударом

    # 2. Удар: саб с падением тона, перегруз, шумовой хвост, широкая стерео-пыль.
    d = np.arange(int(SR * 3.5)) / SR
    sub = np.tanh(np.sin(2 * np.pi * np.cumsum(35 + 85 * np.exp(-d * 9)) / SR) * np.exp(-d * 1.4) * 2.2) * 0.9
    crack = shape(rng.standard_normal(len(d)), hi=3500) * np.exp(-d * 6) * 0.7
    add(sub + crack, boom)
    for pan in (-0.8, 0.8):
        add(shape(rng.standard_normal(len(d)), 2000, 12000) * np.exp(-d * 2.2) * 0.25, boom + 0.01, pan)

    # 3. Полёт: бочка, шумовой пролёт, щипки ре-мажорной пентатоники.
    dk = np.arange(int(SR * 0.4)) / SR
    kick = np.sin(2 * np.pi * np.cumsum(45 + 110 * np.exp(-dk * 30)) / SR) * np.exp(-dk * 9)
    for k in range(9):
        add(kick, at(3.5 + k * 0.5), 0, 0.55 * min(1, 0.5 + k * 0.1))
    f0, f1 = at(3.0), at(8.0)
    s = t[(t >= f0) & (t < f1)] - f0
    wh = shape(rng.standard_normal(len(s)), 400, 3000) * np.sin(np.pi * s / (f1 - f0)) ** 2 * 0.22
    swirl = 0.6 * np.sin(2 * np.pi * 0.7 * s)
    add(wh * (1 + swirl), f0, -0.3)
    add(wh * (1 - swirl), f0, 0.3)

    def pluck(freq, dur=0.9):
        # Карплус-Стронг поблочно: каждый период струны — среднее соседних отсчётов прошлого периода.
        N = int(SR / freq)
        buf, blocks = rng.uniform(-1, 1, N), []
        for _ in range(int(SR * dur) // N + 1):
            blocks.append(buf)
            buf = 0.996 * 0.5 * (buf + np.roll(buf, -1))
        out = np.concatenate(blocks)[: int(SR * dur)]
        return out * np.exp(-np.arange(len(out)) / SR * 3)

    scale = [62, 64, 66, 69, 71, 74, 76, 78, 81, 83, 86]
    tt, end = at(2.62), at(7.9)
    while tt < end:
        add(pluck(hz(scale[rng.integers(len(scale))])), tt, rng.uniform(-0.9, 0.9), 0.22)
        tt += 0.125 * (1 + int(rng.random() < 0.3))

    # 4. Надпись: аккорд ре-мажор (пила через фильтр) и колокольчики на блике.
    t_logo = at(8.2)
    d = np.arange(int(SR * max(0.5, duration - t_logo + 0.4))) / SR
    chord = np.zeros(len(d))
    for note in (38, 50, 54, 57, 62, 66, 69):
        for det in (-0.08, 0.08):
            ph = hz(note + det) * d
            chord += (2 * (ph % 1) - 1) * (0.5 if note < 50 else 0.25)
    add(shape(chord, hi=2200) * np.minimum(1, d / 0.02) * np.exp(-d * 0.45) * 0.12, t_logo - 0.15)
    add(sub[: len(d)] * 0.7, t_logo - 0.15)
    db = np.arange(int(SR * 1.8)) / SR
    for k, note in enumerate((86, 90, 93, 98)):
        bell = (np.sin(2 * np.pi * hz(note) * db) + 0.3 * np.sin(2 * np.pi * hz(note) * 2.76 * db)) * np.exp(-db * 2.5)
        add(bell, at(8.9) + k * 0.12, -0.6 + k * 0.4, 0.12)

    # Сведение: мягкий потолок, затухание в конце, пик -1 дБ.
    out = np.tanh(np.stack([L, R], 1) * 1.2)
    out *= np.clip((duration - t) / 0.6, 0, 1)[:, None]
    out *= 10 ** (-1 / 20) / np.abs(out).max()
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((out * 32767).astype("<i2").tobytes())
