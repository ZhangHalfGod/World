"""Render the V03 motif studies. Requires Python 3 + NumPy. Outputs are relative to this file."""
from pathlib import Path
import wave
import struct
import numpy as np

ROOT = Path(__file__).resolve().parent
SR = 48000
TAU = np.pi * 2
rng = np.random.default_rng(8173)
MOTIFS = {"A": (74, 78, 76, 62), "B": (67, 74, 76, 55), "C": (76, 74, 69, 59)}


def time(s):
    return np.arange(round(SR * s)) / SR


def fade(t, a, b):
    return 0.5 - 0.5*np.cos(np.pi * np.clip((t-a)/(b-a), 0, 1))


def pitch(n):
    return 440 * 2 ** ((n - 69) / 12)


def noise(t, lo, hi):
    freq = np.fft.rfftfreq(len(t), 1/SR)
    filt = (1 - np.exp(-(freq/lo)**4)) * np.exp(-(freq/hi)**4)
    x = np.fft.irfft(np.fft.rfft(rng.normal(size=len(t))) * filt, n=len(t))
    return x / max(x.std(), 1e-6)


def mix(duration, *parts):
    x = np.zeros(round(SR*duration))
    for delay, clip in parts:
        i = round(SR*delay)
        count = min(len(clip), len(x)-i)
        if count > 0:
            x[i:i+count] += clip[:count]
    return x


def level(x, rms):
    return x * min(rms / np.sqrt(np.mean(x*x) + 1e-12), .88/(abs(x).max()+1e-9))


def pipe(note, duration, idx, child=False):
    t = time(duration)
    f = pitch(note)
    # Air jet, small pitch lock on attack, breath flutter and a soft release.
    breath = noise(t, 2, 18)
    shake = fade(t, .17, .45) * np.sin(TAU*(4.7*t + .42*t*t))
    cents = (-40*np.exp(-t/.033) + 5*shake + 1.9*breath - 13*fade(t, duration-.14, duration))
    if child and idx == 1:
        cents -= 18*np.exp(-t/.19)
    ph = TAU/SR * np.cumsum(f*2**(cents/1200))
    env = fade(t,.014,.086) * (1-fade(t,duration-.155,duration-.015))
    body = (np.sin(ph) + .116*np.sin(2*ph+.5) + .055*np.sin(3*ph+.18)
            + .021*np.sin(4*ph+1.7) + .009*np.sin(5*ph))
    body *= (1 + .025*breath + .026*shake - .15*t/duration)*env
    air = .63*noise(t, 1500, 4500) + .37*noise(t, f*.7, f*1.6)
    puff = fade(t, 0, .016)*(1-fade(t, .018, .119))
    leak = .091 if child and idx == 1 else .039
    return body + air*(leak*puff + .028*env) + .07*puff*np.sin(ph*2.04)


def whistle(notes, child=False):
    lengths = [.64, .53, .86]
    return level(mix(3., *((i, pipe(n,lengths[i],i,child)*[.94, .85, 1][i])
                          for i,n in enumerate(notes[:3]))), .098)


def reply(note, kind):
    # All responses share the same attack inflection and a small downward release.
    dragon = kind != "Mother"
    duration = {"Mother":1.94, "Cliff":3.93, "Close":2.72, "Farewell":4.35}[kind]
    f = pitch(note - 24 if dragon else note)
    t = time(duration)
    u = t/duration
    wander = noise(t, 1.5, 10)
    vib = np.sin(TAU*((3.25 if dragon else 5.15)*t + .074*np.sin(TAU*1.36*t)))
    cents = np.interp(u, [0,.045,.14,.29,.56,.69,.84,1], [-120,-57,3,0,7,0,-19,-95])
    cents += (11 if dragon else 14) * vib * fade(u,.11,.46) + 3.1*wander
    if dragon:
        cents += np.interp(u,[0,.048,.155,.42,.61,.72,.86,1],
                           [-275,-136,0,9,-5,0,-130,-360])
    ph = TAU/SR * np.cumsum(f*2**(cents/1200))
    env = fade(u,.01,.135) * (1-fade(u,.59,.995))
    if not dragon:
        # A nasal, closed-mouth vocalise. No voice samples.
        y = np.zeros_like(t)
        for k in range(1,18):
            hz = k*f
            weight = (.96*np.exp(-((hz-290)/160)**2) + .27*np.exp(-((hz-550)/162)**2)
                      + .11*np.exp(-((hz-1140)/250)**2) + .032*np.exp(-((hz-2380)/390)**2))
            y += weight*np.sin(k*ph+.38*k**1.6) / k**.43
        y = (y + .012*noise(t,580,3600))*env*(1+.026*wander+.032*vib)
        y += .012*noise(t,850,2900)*fade(u,0,.034)*(1-fade(u,.035,.15))
        return level(y,.112)
    # A pitched call supported by moving resonances, a rough undertone and air.
    strength = {"Cliff":1., "Close":.52, "Farewell":.33}[kind]
    swell = fade(u,.06,.37)*(1-fade(u,.48,.89))
    rough = noise(t, 12, 52)
    glottis = ph + .045*strength*rough
    y = np.zeros_like(t)
    for k in range(1,28):
        hz = k*f
        w = (1.15*np.exp(-((hz-118)/105)**2)
             + (.25+.5*strength)*np.exp(-((hz-250)/128)**2)
             + .29*strength*np.exp(-((hz-545)/154)**2)
             + .115*strength*np.exp(-((hz-990)/246)**2))
        y += w/k**.52 * np.sin(k*glottis + k**1.32*.71 + .21*k*strength*swell)
    y += strength*(.16*np.sin(.5*ph)+.17*np.sin(2.5*ph+.4*rough))
    y *= (1+.044*wander+.061*rough*strength)*(.73+.34*swell)
    y = np.tanh(y*.78)*env
    air = .77*noise(t,65,265) + .15*noise(t,210,950) + .04*noise(t,890,2300)
    # Uneven throat pulses and a breath on the loose edges of the call.
    pulse = np.sin(.25*ph+.14*rough+.5*np.sin(4.8*t))
    edge = 1-fade(u,.06,.27)+fade(u,.64,.91)
    throat = (.56*noise(t,150,470)+.19*noise(t,360,1200)+.06*noise(t,1350,2900))
    throat *= (.58+.42*pulse) * (1+.25*rough)
    y *= (1 + (.073+.16*edge)*pulse) * (1-.24*fade(u,.5,.59)+.19*fade(u,.59,.72))
    y += (.053+strength*.092)*air*fade(u,0,.076)*(1-fade(u,.49,1))
    y += (.063+.15*edge)*throat*fade(u,0,.082)*(1-fade(u,.69,1))
    y += .16*edge*np.sin(.5*ph+.27*rough)*fade(u,.008,.07)*(1-fade(u,.71,.975))
    if kind == "Farewell":
        y *= 1-.51*fade(u,.48,.57)*(1-fade(u,.57,.69))
    return level(y, {"Cliff":.155,"Close":.122,"Farewell":.10}[kind])


def space(x, tail, wet, distance):
    """Stereo reflections for previews only."""
    t = time(tail)
    n = len(x)+len(t)-1
    size = 1 << (n-1).bit_length()
    source = np.fft.rfft(x,size)
    out = []
    for channel in range(2):
        ir = noise(t,54,4200 if distance else 7000)*fade(t,.022,.071)*np.exp(-6.8*t/tail)
        ir = ir/np.linalg.norm(ir)
        for delay, amount in ((.036,.35),(.077,.28),(.116,.18)):
            ir[round(SR*(delay*(2.6 if distance else 1)+channel*.009))] += amount
        z = np.fft.irfft(source*np.fft.rfft(ir,size),size)[:n]
        z[:len(x)] = z[:len(x)]*wet + x
        z[len(x):] *= wet
        out.append(z)
    return np.stack(out,axis=1)


def scene(duration, *parts):
    x = np.zeros((round(SR*duration),2))
    for delay,clip,gain in parts:
        i = round(delay*SR)
        count = min(len(clip),len(x)-i)
        x[i:i+count] += gain*clip[:count]
    x[-round(.26*SR):] *= fade(time(.26),.26,0)[:,None]
    return x*min(1,.87/(np.max(abs(x))+1e-9))


def write(path,x):
    p = ROOT/path
    p.parent.mkdir(parents=True, exist_ok=True)
    assert np.isfinite(x).all() and np.max(np.abs(x)) < .98
    with wave.open(str(p),"wb") as w:
        w.setparams((1 if x.ndim==1 else x.shape[1],2,SR,0,"NONE",""))
        w.writeframes(np.rint(x*32767).astype("<i2").tobytes())


def midi(name,notes):
    # Format 0, one beat per second; 480 ticks per quarter.
    def vlq(n):
        out = [n & 127]
        while n >= 128:
            n >>= 7
            out.insert(0,128 | (n & 127))
        return bytes(out)
    track = bytearray(b"\x00\xff\x51\x03\x0f\x42\x40\x00\xc0\x4e\x00\xc1\x35")
    prev = 0
    for i,(n,at,dur) in enumerate(zip(notes,[0,480,960,1656],[306,254,413,875])):
        ch = int(i==3)
        track += vlq(at-prev) + bytes([0x90+ch,n,76])
        track += vlq(dur) + bytes([0x80+ch,n,0])
        prev = at+dur
    track += b"\x00\xff\x2f\x00"
    (ROOT/name/f"V03_{name}.mid").write_bytes(b"MThd"+struct.pack(">IHHH",6,0,1,480)
                                               + b"MTrk"+struct.pack(">I",len(track))+track)

def passage(voices):
    # Time-compressed preview only. No answer in the adult's room.
    t = time(25)
    wind = []
    for _ in range(2):
        rumble = noise(t,50,238)
        air = noise(t,330,2200)
        wind.append((.011*rumble+.0038*air)*(.93+.14*noise(t,.1,1.2)) *
                    (.17+.88*fade(t,12,15)) * fade(t,0,1)*(1-fade(t,21,25)))
    wind = np.column_stack(wind)
    t = time(3.7)
    gate = ((.019*noise(t,53,198)+.006*noise(t,520,2800))*fade(t,0,1.1)
            + .015*np.sin(TAU*73.42*t)*fade(t,0,.33))*(1-fade(t,1,3.7))
    t = time(2.25)
    wing = (.052*noise(t,33,146)+.014*noise(t,145,690))*fade(t,.05,.91)*(1-fade(t,.91,2.18))
    wing = np.stack([wing*(1-fade(t,.66,1.75)),wing*fade(t,.16,1.16)],axis=1)
    return scene(25, (0,wind,1),(.5,space(voices["Child"],1.2,.26,False),.81),
                 (3.95,space(voices["Mother"],1.3,.25,False),1),
                 (8.1,space(voices["Call"],.86,.18,False),.91),
                 (10.84,space(gate,1.3,.3,True),1),(16.65,space(voices["Cliff"],4,.48,True),1),
                 (19.1,wing,1))


def main():
    for name,notes in MOTIFS.items():
        voices = {"Call":whistle(notes), "Child":whistle(notes,True)}
        for kind in ["Mother","Cliff","Close","Farewell"]:
            voices[kind] = reply(notes[3],kind)
        for k,x in voices.items():
            write(f"{name}/V03_{name}_{k}.wav",x)
        midi(name,notes)
        demo = scene(14, (.26,space(voices["Child"],1,.2,False),.85),
                     (3.71,space(voices["Mother"],1.15,.24,False),1),
                     (6.16,space(voices["Call"],.9,.18,False),.86),
                     (9.61,space(voices["Cliff"],3.4,.4,True),1))
        write(f"Listen/{name}.wav",demo)
        if name=="A":
            write("Listen/A_Passage.wav",passage(voices))
            write("Listen/A_Farewell.wav",scene(7.5,(.36,space(voices["Farewell"],3.3,.33,True),1)))


if __name__ == "__main__":
    main()
