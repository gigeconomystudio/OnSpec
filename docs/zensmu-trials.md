# ZenSMU trials

ZenSMU reads a Ryzen's FCLK and power limits from the processor's management unit, through the
`ryzen_smu` kernel driver. OnSpec records where it has tried ZenSMU itself, as this fact in the
processor's profile:

```toml
[facts.zensmu]
value = "tried"
status = "confirmed"
source = "https://github.com/gigeconomystudio/OnSpec/blob/main/docs/zensmu-trials.md"
confirmations = 1
```

The fact doesn't gate anything. ZenSMU's own answer decides what OnSpec reads: where it is
installed, OnSpec asks it once and remembers a refusal. On a processor without the fact, Set up still
offers ZenSMU, and says first that OnSpec hasn't tried it there and to save your work. ZenSMU's own
support table is not enough to add the fact, and neither are reports from shares: only a trial
recorded here is.

## How to try a processor

1. Save open work on the computer. Note the end of the kernel log.
2. With ZenSMU and its driver installed, run `zensmu --json telemetry` and `zensmu --json pbo get`
   once each from a terminal, and keep what they print.
3. Read the kernel log again. Leave the computer running for a day of normal use.
4. If both commands gave readings and nothing went wrong, add a row below and the fact to the
   processor's profile. If either refused or the computer misbehaved, add a row saying so and leave
   the fact out.

## Record

| Processor | Family, model | ZenSMU | Result |
|---|---|---|---|
| Ryzen 9 5900X (Vermeer) | 25, 33 | 0.13.17 | Tried, December 2026: FCLK and the power limits read on every check, no trouble. |
| Threadripper PRO 5995WX (Chagall) | 25, 8 | 0.13.17 | Not readable yet, December 2026. The driver loads and ZenSMU's own check is healthy, but it refuses the telemetry: "unsupported PM table version 0x00380005 (size 0x1BB0) for Chagall (Zen 3 TR)", so FCLK is not read. The computer froze once on an earlier day after ZenSMU had been set up; the cause was not proven, and a later install ran without trouble. |
