"""Compares a captured audio WAV against a reference WAV (pure Python, no numpy).

  python tools/audio_xcorr.py <captured.wav> <reference.wav> [window_s=2] [step_s=5]

Both files are reduced to a 100 Hz loudness envelope (mean |sample| of the mono mix per 10 ms).
For each window of the capture it finds the reference position (searched over the whole file) with the best normalized
correlation and prints it. In-order playback shows a constant offset and high correlation;
repeats, skips and stale-buffer replays show jumping offsets and low correlation.
"""
import struct
import sys
import wave


def envelope(path, rate_out=100):
    with wave.open(path, 'rb') as w:
        ch, width, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        assert width == 2, 'expects 16-bit PCM'
        data = w.readframes(n)
    samples = struct.unpack('<%dh' % (len(data) // 2), data)
    hop = rate // rate_out
    env = []
    frame = ch * hop
    for i in range(0, len(samples) - frame + 1, frame):
        chunk = samples[i:i + frame]
        env.append(sum(abs(v) for v in chunk) / len(chunk))
    return env


def ncorr(a, b):
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    num = da = db = 0.0
    for x, y in zip(a, b):
        x -= ma
        y -= mb
        num += x * y
        da += x * x
        db += y * y
    return num / ((da * db) ** 0.5) if da > 0 and db > 0 else 0.0


def main():
    cap, ref = envelope(sys.argv[1]), envelope(sys.argv[2])
    win = int(float(sys.argv[3]) * 100) if len(sys.argv) > 3 else 200
    step = int(float(sys.argv[4]) * 100) if len(sys.argv) > 4 else 500
    prev = None
    good = total = 0
    for start in range(0, len(cap) - win, step):
        a = cap[start:start + win]
        if max(a) < 50:  # silence
            continue
        best, bestpos = -2.0, 0
        for pos in range(0, len(ref) - win):
            c = ncorr(a, ref[pos:pos + win])
            if c > best:
                best, bestpos = c, pos
        off = bestpos - start
        prev = off
        total += 1
        good += best > 0.8
        print('cap t=%6.1fs -> ref t=%7.2fs  corr=%.3f  offset=%+.2fs' % (start / 100, bestpos / 100, best, off / 100))
    print('windows with corr > 0.8: %d / %d' % (good, total))


if __name__ == '__main__':
    main()
