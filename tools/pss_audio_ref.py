"""Extracts the PCM audio track of a PSS movie to a WAV, as reference for audio checks.

  python tools/pss_audio_ref.py <movie.pss> <out.wav>

PSS audio is MPEG-PS private stream 1 (0xBD) with a 4-byte sub-header (FF A0 00 00). The
concatenated payload starts with an SShd/SSbd header (40 bytes) followed by 16-bit PCM in
512-byte left / 512-byte right interleave. Output: 48 kHz stereo 16-bit.
"""
import struct
import sys
import wave


def main():
    data = open(sys.argv[1], 'rb').read()
    out = bytearray()
    i, n = 0, len(data)
    while i + 4 <= n:
        if data[i] != 0 or data[i + 1] != 0 or data[i + 2] != 1:
            i += 1
            continue
        code = data[i + 3]
        if code == 0xBA:  # pack header (MPEG-2)
            stuffing = data[i + 13] & 7 if i + 14 <= n else 0
            i += 14 + stuffing
            continue
        if code == 0xB9:
            break
        if code < 0xBB:
            i += 4
            continue
        length = struct.unpack('>H', data[i + 4:i + 6])[0]
        end = i + 6 + length
        if code == 0xBD:
            hdr = data[i + 8]
            p = i + 9 + hdr
            if p < end and data[p] == 0xFF:
                p += 4
            out += data[p:end]
        i = end
    if out[:4] == b'SShd':
        out = out[40:]
    pcm = bytearray()
    for b in range(0, len(out) - 1023, 1024):
        left, right = out[b:b + 512], out[b + 512:b + 1024]
        for k in range(0, 512, 2):
            pcm += left[k:k + 2] + right[k:k + 2]
    with wave.open(sys.argv[2], 'wb') as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(48000)
        w.writeframes(bytes(pcm))
    print('%s: %.1f s' % (sys.argv[2], len(pcm) / 4 / 48000))


if __name__ == '__main__':
    main()
