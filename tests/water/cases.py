"""Cases for the `qundis_total` macro (custom_templates/water_meter.jinja).

The water meter is a Qundis radio meter heard by rtl_433 (protocol 104, wM-Bus C1).
rtl_433 checks the CRC and publishes the frame as hex, but does not understand
Qundis' manufacturer-specific layout, so the macro pulls the meter's own counter
(8 BCD digits, litres) out of the two frame types the meter alternates between:

  short, CI 0x72: `3c44 ...` with the counter after DIF/VIF `0c13`
  long,  CI 0x78: `5344 ...` with the counter after `c113ffff`

docs/utilities-tracking-design.md asks for two checks before a reading reaches the
recorder: a counter going backwards is rejected, and an implausible jump is not
recorded. A rejected frame keeps the previous state.

The frames are real captures with the meter id and the counter replaced (the id
here is 12345678), so the layout is the meter's but no real serial is published.
Each case gives the frame (`data`) and the sensor's previous state (`prev`).
"""

ID = "78563412"  # 12345678, little-endian as on air


def short(bcd, mid=ID):
    """CI 0x72 frame; `bcd` is the counter as on air (little-endian BCD)."""
    return ("3c449344" + mid + "3537724304112393443507df0000200c13" + bcd
            + "4c1344494200426c3f3ccc081376805100c2086c5f3a326cffff046d290f5e3b")


def long(bcd):
    """CI 0x78 frame."""
    return ("53449344" + ID + "353778077943041123934435070dff5f350082df0000610107c113ffff"
            + bcd + "3f3c444942005f3a768051009a07b80713069704a404f604ee04a6035700de00000354032f046d2b0f5e3b")


CASES = [
    dict(name="short frame decodes", data=short("25505200"), prev="524.9", expect="525.025",
         finding="baseline: 0c13 25505200 is 00525025 litres"),
    dict(name="long frame decodes", data=long("25505200"), prev="524.9", expect="525.025",
         finding="baseline: the meter alternates frame types; both carry the counter"),
    dict(name="digit order is little-endian", data=short("01020304"), prev="unknown",
         expect="4030.201", finding="BCD bytes arrive least significant first"),
    dict(name="counter read at its offset, not the first 0c13", data=short("25505200", "0c139999"),
         prev="unknown", expect="525.025",
         finding="an id or field holding 0c13 must not be read as the counter"),
    dict(name="first reading is accepted", data=short("25505200"), prev="unknown",
         expect="525.025", finding="a new sensor starts as 'unknown'"),
    dict(name="unavailable previous is accepted", data=long("25505200"), prev="unavailable",
         expect="525.025", finding="after expire or restart the state is not a number"),
    dict(name="same reading is kept", data=short("25505200"), prev="525.025",
         expect="525.025", finding="no flow: the counter repeats"),
    dict(name="a backwards counter is rejected", data=short("24505200"), prev="525.025",
         expect="525.025", finding="design: a decrease is rejected, not recorded"),
    dict(name="one litre back is rejected", data=short("24505200"), prev="525.025",
         expect="525.025", finding="design: straddles the >= check (525.024 < 525.025)"),
    dict(name="one litre forward is accepted", data=short("26505200"), prev="525.025",
         expect="525.026", finding="the >= check must not swallow small flow"),
    dict(name="a jump under 10 m3 is accepted", data=short("25505200"), prev="515.1",
         expect="525.025", finding="design: limit straddle, 9.925 m3 since the last state"),
    dict(name="a jump over 10 m3 is rejected", data=short("25505200"), prev="515.0",
         expect="515.000", finding="design: limit straddle, 10.025 m3 since the last state"),
    dict(name="non-BCD counter is rejected", data=short("2550f200"), prev="525.0",
         expect="525.000", finding="a hex digit is not a reading"),
    dict(name="truncated frame is rejected", data=short("25505200")[:50], prev="525.0",
         expect="525.000", finding="partial frame"),
    dict(name="other frame type is rejected", data="2f446850" + "00" * 44, prev="525.0",
         expect="525.000", finding="a frame without the counter keeps the state"),
    dict(name="nothing decodable and no state", data="", prev="unknown", expect="unknown",
         finding="the sensor must not invent a 0 for the recorder"),
]
