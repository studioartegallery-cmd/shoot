# Stops and exposure: a condensed manual

## What a stop is

One stop is a doubling or a halving of light. One stop more means twice the light reaching the sensor, one stop less
means half.

Light multiplies, but stops simply add up. Three stops more is 2 × 2 × 2 = 8 times the light, not 3 times. That is what
makes stops convenient: you add and subtract them like ordinary numbers, and every control on the camera speaks the same
unit.

```math
\text{light ratio} = 2^{\text{stops}} \qquad \text{stops} = \log_2(\text{light ratio})
```

| Stops | Light ratio |
|---|---|
| 1/3 | 1.26 × |
| 1/2 | 1.41 × |
| 2/3 | 1.59 × |
| 1 | 2 × |
| 2 | 4 × |
| 3 | 8 × |
| 4 | 16 × |
| 5 | 32 × |
| 6 | 64 × |
| 8 | 256 × |
| 10 | 1,024 × (about 1,000) |

A minus sign divides instead of multiplying: -3 stops is 1/8 of the light. Our eyes judge brightness by ratios, so a
one-stop step looks like the same jump whether the scene is dim or bright.

## Reading the exposure meter

The difference between two meter readings is plain subtraction. A reading of -3 and one of +3 are 6 stops apart, so the
brighter area sends 64 times more light than the darker one.

**The scale.** 0 is the exposure the meter considers correct. Each large mark is 1 stop and each small mark is 1/3 stop,
which is Canon's default step (a custom function can switch it to 1/2 stop). Past ±3 the marker stays at the end of the
scale, so a reading stuck at the end means "3 or more", not exactly 3.

**What the marker shows depends on the mode.**

- In M, it shows how far your settings are from the meter's choice. +1 means one stop brighter than the meter would make
  it.
- In Av, Tv and P the camera sets the exposure itself, and the marker shows the exposure compensation you dialed in.
- With spot or partial metering you can point at different areas and read each one. Each reading tells you how that area
  will come out compared with middle grey.

| Reading A | Reading B | Difference | Light ratio |
|---|---|---|---|
| +1 | +2 | 1 stop | 2 × |
| -2/3 | +1/3 | 1 stop | 2 × |
| -1 | +2 | 3 stops | 8 × |
| -1 1/3 | +1 | 2 1/3 stops | about 5 × |
| -3 | +3 | 6 stops | 64 × |

To subtract thirds quickly, count the small marks between the two readings and divide by three. Compare only readings
taken with the same settings and the same metering mode.

## The three controls, in stops

Shutter speed, aperture and ISO all move brightness in the same unit. One stop from any of them gives the same change in
brightness; they differ only in the side effect that comes with it.

| Control | Full stops, one stop per step | One stop brighter | Side effect |
|---|---|---|---|
| Shutter speed | 1/2000 · 1/1000 · 1/500 · 1/250 · 1/125 · 1/60 · 1/30 · 1/15 · 1/8 | Slower: 1/125 → 1/60 | Motion blur, camera shake |
| Aperture | f/1.4 · f/2 · f/2.8 · f/4 · f/5.6 · f/8 · f/11 · f/16 · f/22 | Wider (smaller number): f/8 → f/5.6 | Less depth of field |
| ISO | 100 · 200 · 400 · 800 · 1600 · 3200 · 6400 · 12800 | Higher: 400 → 800 | More noise, less dynamic range |

With the dials in 1/3 steps, three clicks make one stop on any of them:

| Control | One stop in thirds |
|---|---|
| Shutter speed | 1/125 · 1/160 · 1/200 · 1/250 |
| Aperture | f/5.6 · f/6.3 · f/7.1 · f/8 |
| ISO | 400 · 500 · 640 · 800 |

**Shutter speed.** Halving the time halves the light. Handheld without stabilization, a rule of thumb is
1/(focal length) or faster. A stabilizer stretches this by several stops for still subjects, but does nothing for
subjects that move. The R5 Mark II has one in its body. The R50 has none in the body, but some lenses have their own
(marked **IS** in the name), and with such a lens the same applies to the R50.

**Aperture.** The f-number is a ratio. Each time it grows by about 1.4 (the square root of 2), the area of the opening
halves, which is why the series looks irregular. Doubling the f-number costs 2 stops: f/4 to f/8 is 2 stops less light.
Most lenses are sharpest 2 to 3 stops below their widest aperture, and on a 45 megapixel sensor diffraction starts to
soften fine detail from about f/8 to f/11.

**ISO.** ISO adds no light; it amplifies what the sensor already collected. Each stop of ISO above 100 costs roughly a
stop of dynamic range, and noise shows up sooner in the shadows. When you can, get the light from shutter or aperture
first.

## Trading stops: equivalent exposures

Any combination gives the same brightness as long as the stops added on one control are taken away on another. Every row
below produces the same exposure:

| Shutter | Aperture | ISO | What changes |
|---|---|---|---|
| 1/125 | f/8 | 100 | Starting point |
| 1/250 | f/5.6 | 100 | Less motion blur, less depth of field |
| 1/500 | f/4 | 100 | Freezes motion, shallow focus |
| 1/60 | f/11 | 100 | More depth of field, more risk of blur |
| 1/30 | f/16 | 100 | Deep focus, diffraction starts to show, tripod |
| 1/250 | f/8 | 200 | Same depth of field, faster shutter, slightly more noise |

**Exposure value (EV)** sums up a shutter and aperture pair in one number. One EV is one stop. A higher EV lets in less
light and suits a brighter scene.

```math
EV = \log_2 \frac{N^2}{t}
```

N is the f-number and t the shutter time in seconds. f/8 at 1/125 gives log2(64 × 125) ≈ 13, and so do the other ISO 100
rows above.

Typical light as EV at ISO 100 (approximate; each doubling of ISO lets you use one EV more):

| Scene | EV at ISO 100 |
|---|---|
| Sun on snow or sand | 16 |
| Full sun, clear sky | 15 |
| Light overcast | 14 |
| Overcast | 13 |
| Heavy overcast or open shade | 12 |
| Office or shop lighting | 7 to 8 |
| Home interior in the evening | 5 to 7 |
| Candlelight close-up | 4 to 5 |

The old "sunny 16" rule comes from the EV 15 row: in full sun, f/16 at 1/ISO, so f/16 at 1/100 or 1/125 at ISO 100.

## What the meter aims for

The meter makes whatever it measures come out as middle grey. It cannot tell white paint from a grey wall or a black
cloth, so it pulls all of them toward the same grey.

That is why a white subject comes out dull and grey, and a dark subject comes out washed out. The fix is to tell the
camera where the tone really belongs, in stops above or below 0:

| Tone you are metering | Place it at |
|---|---|
| White that must keep texture | +2 |
| Light tones: pale skin, light paint | +1 |
| Middle tones: grey card, green grass, clear north sky | 0 |
| Dark tones: dark paint, dark wood | -1 |
| Black that must keep texture | -2 |

**How to apply it.**

- In M: spot-meter the tone and turn shutter, aperture or ISO until the marker sits at the value in the table.
- In Av, Tv or P: dial the same value as exposure compensation. In M with Auto ISO, exposure compensation still works and
  moves the ISO.
- With a grey card in the same light as the subject: meter the card, set it to 0, and every other tone falls where it
  should.

**Metering modes.** Evaluative reads the whole frame and guesses the subject; it is usually right and goes wrong mostly
with large white or dark areas. Partial and spot read a small area and are the tools for measuring single tones.
Center-weighted averages the frame with more weight in the middle.

After shooting, the histogram and the highlight warning are the real check: the meter predicts, the histogram tells you
what happened.

## Measuring scene contrast

Spot-meter the brightest and the darkest areas that must keep detail, then subtract: the result is the scene's contrast
in stops, and it tells you whether everything fits in one exposure.

1. Set M and spot metering. Leave the settings alone while you measure.
2. Point at the brightest area that needs detail and note the reading, for example +2 2/3.
3. Point at the darkest area that needs detail and note it, for example -2 2/3.
4. Subtract: +2 2/3 minus -2 2/3 = 5 1/3 stops, a difference in light of about 40 ×.
5. Compare with what the sensor can hold, then decide where to put the exposure.

If the marker sits at the end of the scale, the real value may be further out. Change the shutter until it comes inside,
and add the stops you changed to the reading.

Rough limits for a modern full-frame sensor in raw at ISO 100 (approximate; test your own camera as described below):

| What happens | Meter reading of that area |
|---|---|
| Highlights start to clip | about +3 to +3 1/3 |
| White with full texture | about +2 to +2 1/3 |
| Shadows still clean | down to about -4 to -5 |
| Shadows usable after lifting, with some noise | down to about -6 to -7 |

A 6-stop scene fits easily. A 9 or 10-stop scene can still fit if you expose for the highlights and lift the shadows in
darktable. Beyond about 10 stops (a window seen from a dark room, sunlit sky over deep shade) something has to give: let
one end go, add light to the shadows, or bracket and merge.

**Expose to the right.** In raw, the cleanest file is the brightest one that does not clip the highlights that matter.
Place the brightest important area around +2 1/3 to +2 2/3, then bring the overall brightness down in darktable if
needed.

**Find your camera's real limits once.** Photograph a plain wall, evenly lit and out of focus, in M at ISO 100. Set the
meter to 0, choosing an aperture that puts the shutter near 1/8 s. From there take one frame per stop by changing only
the shutter, three clicks at a time: 7 stops darker (down to about 1/1000) and 4 stops brighter (up to about 2 s). Count
the stops yourself, because the meter's scale ends at ±3. Open the raw files in darktable with the raw overexposed
indicator on. The first frame where the wall shows as clipped marks your highlight limit; the frames where the wall turns
to visible noise once lifted mark your shadow limit.

## Other things counted in stops

ND filters, flash power and the distance of a lamp also work in stops, so they combine with shutter, aperture and ISO by
simple addition.

**ND filters**

| Filter | Optical density | Stops |
|---|---|---|
| ND2 | 0.3 | 1 |
| ND4 | 0.6 | 2 |
| ND8 | 0.9 | 3 |
| ND64 | 1.8 | 6 |
| ND256 | 2.4 | 8 |
| ND1000 | 3.0 | about 10 |

**Flash power.** 1/1, 1/2, 1/4, 1/8, 1/16 and so on: each step is one stop less. Flash exposure compensation is also set
in stops.

**Distance of a lamp.** The light on the subject falls with the square of the distance (inverse square law).

| Lamp distance | Change in exposure |
|---|---|
| × 0.5 (twice as close) | +2 stops |
| × 0.7 | +1 stop |
| × 1.4 | -1 stop |
| × 2 (twice as far) | -2 stops |

This is exact for a small lamp. A softbox used close to the subject is a large source, and its light falls off more
slowly: halving the distance gains less than 2 stops. Meter again after moving it.

**Number of lamps.** Two identical lamps aimed at the same spot give one stop more than one lamp; four give two stops
more.

## Even light: the light sensor in Shoot

To photograph a painting or a print you want the same light everywhere on it. Shoot's
[light sensor](README.md#light-sensor) measures this in stops. Put its five boxes on white parts of the surface: each
shows how far it is above or below the average, and **Brightest to darkest** is the difference between the two ends.

| Brightest to darkest | Difference in light |
|---|---|
| 0.15 stop (even: shown in green) | about 1.11 × |
| 1/3 stop | 1.26 × |
| 1/2 stop | 1.41 × |
| 1 stop | 2 × |

Move or turn your lamps until the difference is 0.15 stop or less. The sensor only compares one part of the surface with
another; the exposure meter is still what sets the exposure.

## Deciding what to change

First work out how many stops you need and in which direction, then take them from the control whose side effect you can
best afford.

1. Find the gap. If the marker reads -1 2/3 and you want 0, you need +1 2/3 stops: five clicks in 1/3 steps.
2. Decide what must not change: freezing or showing motion (shutter), depth of field (aperture), or noise (ISO).
3. Take the clicks from the control you are free to move.
4. If that control runs out of range, take the rest from a second one.
5. Still too bright with the fastest shutter, the smallest useful aperture and ISO 100: add an ND filter. Still too dark:
   add light, or accept a higher ISO.

| What matters most | Keep this fixed | Take the stops from |
|---|---|---|
| Freezing a moving subject | Fast shutter | Aperture, then ISO |
| Everything sharp front to back (landscapes) | Aperture around f/8 to f/11 | Shutter on a tripod, then ISO |
| A flat painting or print | Aperture where the lens is sharpest, often f/5.6 to f/8 | Shutter on a tripod, then ISO |
| Soft background | Wide aperture | Shutter, then ND if too bright |
| Cleanest possible file | ISO 100 | Shutter on a tripod, then aperture |
| Blurred water or crowds | Slow shutter | Aperture, ISO 100, then ND |

**Which mode does the work for you.**

- Av: you choose the aperture, the camera sets the shutter.
- Tv: you choose the shutter, the camera sets the aperture.
- Fv: each value can be left on auto or set by hand.
- M: you set everything; the meter only advises.
- M with Auto ISO: you fix shutter and aperture, the camera sets ISO, and exposure compensation still applies.

## Worked examples

**1. Spot readings of -2 2/3 and +2 2/3.** In M with spot metering, a dark area reads -2 2/3 and a bright area reads
+2 2/3. The scene spans 5 1/3 stops, a difference of about 40 ×, which the sensor holds easily. The bright area is at the
top of the range for exposing to the right, so keep these settings. If the highlight warning shows, take away 1/3 stop.
Set the final brightness in darktable.

**2. Too dark by 1 2/3 stops.** M at 1/125, f/8, ISO 400, and the marker reads -1 2/3. Any one of these brings it to 0,
five clicks each:

- Shutter 1/125 → 1/40
- Aperture f/8 → f/4.5
- ISO 400 → 1250
- Or split it: shutter to 1/60 (+1) and ISO to 640 (+2/3)

**3. A painting with large white areas.** Evaluative metering turns the white ground grey. Spot-meter a white area that
must keep its texture and adjust until it reads +2. Or hold a grey card in front of the painting, meter it at 0, then
remove it. Keep ISO 100 and f/8, where most lenses are sharp, on a tripod, and let the shutter take whatever the light
needs.

**4. Moving the lamps closer.** Small lamps at 2 m give 1/30 at f/8, ISO 100. At 1 m the light is 4 times stronger, so
2 stops more: the same exposure now needs 1/125. With softboxes the gain is smaller, so meter again.

**5. Blurring water in daylight.** Full sun at ISO 100 gives f/16 at 1/100, and you want 2 seconds. From 1/100 to 2 s is
200 times longer, about 7 2/3 stops. An 8-stop ND256 filter gives about 2.5 s at f/16.

## Quick reference card

- 1 stop = twice or half the light. Light ratio = 2 to the power of the stops.
- Difference between two readings = subtraction. -3 and +3 are 6 stops apart, 64 ×.
- In 1/3 steps, 3 clicks = 1 stop on any dial.
- Shutter: 1/1000 · 1/500 · 1/250 · 1/125 · 1/60 · 1/30 · 1/15
- Aperture: f/1.4 · f/2 · f/2.8 · f/4 · f/5.6 · f/8 · f/11 · f/16 · f/22
- ISO: 100 · 200 · 400 · 800 · 1600 · 3200 · 6400
- Double the f-number = 2 stops less. Double the distance of a small lamp = 2 stops less.
- ND8 = 3 stops, ND64 = 6, ND1000 = about 10.
- The meter turns everything into middle grey: textured white +2, textured black -2.
- Raw highlights clip at roughly +3: keep the brightest area that matters below that.
- Sunny 16: full sun, f/16, shutter 1/ISO.
- Light sensor: brightest to darkest 0.15 stop or less is even.
