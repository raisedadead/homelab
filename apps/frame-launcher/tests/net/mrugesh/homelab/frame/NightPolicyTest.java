package net.mrugesh.homelab.frame;

import java.time.ZoneId;
import java.time.ZonedDateTime;

import net.mrugesh.homelab.frame.NightPolicy.Light;
import net.mrugesh.homelab.frame.NightPolicy.Mode;

public final class NightPolicyTest {
  private static final ZonedDateTime EVENING = ZonedDateTime.parse("2025-01-10T22:00Z");
  private static final ZonedDateTime NOON = EVENING.minusHours(10);
  private static final long HOUR = 3_600_000L;

  public static void main(String[] args) {
    endpointsAndIdle();
    gestures();
    scheduleAndClock();
    resumeAndRestart();
    daylightSaving();
    manualAndBrightness();
    System.out.println("Night policy passed");
  }

  private static NightPolicy defaults() {
    return new NightPolicy(Mode.AUTOMATIC, true, NightPolicy.DEFAULT_START, NightPolicy.DEFAULT_END);
  }

  private static void endpointsAndIdle() {
    NightPolicy p = defaults();
    check(p.refresh(NOON, true, 0) == 10 * HOUR && p.light() == Light.NORMAL, "daytime");
    check(p.refresh(EVENING.minusNanos(1_000_000), true, 10 * HOUR - 1) == 1, "last millisecond");
    check(p.refresh(EVENING, true, 10 * HOUR) == 90_000 && p.light() == Light.DIM, "22:00");
    check(p.refresh(EVENING.plusSeconds(89), true, 10 * HOUR + 89_000) == 1_000, "not early");
    check(p.refresh(EVENING.plusSeconds(90), true, 10 * HOUR + 90_000) == 9 * HOUR - 90_000
        && p.light() == Light.SLEEP, "idle expiry schedules morning only");
    p.refresh(EVENING.plusHours(2), true, 12 * HOUR);
    check(p.light() == Light.SLEEP, "midnight is not a new interval");
    check(p.refresh(EVENING.plusHours(9), true, 19 * HOUR) == 15 * HOUR
        && p.light() == Light.NORMAL, "07:00");
  }

  private static void gestures() {
    NightPolicy p = defaults();
    p.refresh(EVENING, true, 0);
    p.beginTouch();
    p.refresh(EVENING.plusSeconds(95), true, 95_000);
    check(p.light() == Light.DIM && !p.endTouch(true, 95_000), "hold cannot blank mid-gesture");
    p.refresh(EVENING.plusSeconds(185), true, 185_000);
    p.beginTouch();
    check(p.consumingTouch() && p.endTouch(false, 186_000) && p.light() == Light.SLEEP,
        "cancelled gesture stays black");
    p.beginTouch();
    check(p.consumingTouch() && p.light() == Light.SLEEP, "wake gesture held until final up");
    check(p.endTouch(true, 187_000) && p.light() == Light.DIM, "wake release consumed");
    check(p.refresh(EVENING.plusSeconds(187), true, 187_000) == 90_000, "fresh idle interval");
    p.beginTouch();
    check(!p.consumingTouch() && !p.endTouch(true, 188_000), "next deliberate tap delivered");
    p.refresh(EVENING.plusSeconds(278), true, 278_000);
    check(p.light() == Light.SLEEP, "idle again after wake");
  }

  private static void scheduleAndClock() {
    NightPolicy p = new NightPolicy(Mode.AUTOMATIC, true, 9 * 60 + 15, 17 * 60);
    check(p.refresh(NOON, true, 0) == 90_000 && p.light() == Light.DIM, "custom daytime range");
    p.refresh(NOON.plusHours(5), true, 5 * HOUR);
    check(p.light() == Light.NORMAL, "custom range end excluded");
    for (NightPolicy off : new NightPolicy[] {
        new NightPolicy(Mode.AUTOMATIC, false, 0, 23 * 60),
        new NightPolicy(Mode.AUTOMATIC, true, 0, 0)}) {
      check(off.refresh(NOON, true, 0) == NightPolicy.NEVER && off.light() == Light.NORMAL,
          "disabled or empty range");
    }
    p = defaults();
    check(p.refresh(EVENING, false, 0) == NightPolicy.NEVER && p.light() == Light.NORMAL,
        "no automatic dim on reset clock");
    p.refresh(EVENING, true, 1);
    check(p.light() == Light.DIM, "clock corrected");
    p.refresh(EVENING.withZoneSameInstant(ZoneId.of("America/New_York")), true, 2);
    check(p.light() == Light.NORMAL, "zone change at the same instant");
  }

  private static void resumeAndRestart() {
    NightPolicy p = defaults();
    p.refresh(EVENING, true, 0);
    check(p.refresh(EVENING.plusMinutes(40), true, 10_000) == 80_000,
        "wall clock correction does not advance idle time");
    p.refresh(EVENING.plusMinutes(42), true, 130_000);
    check(p.light() == Light.SLEEP, "resume after idle deadline");
    p.refresh(EVENING.plusDays(1), true, 24 * HOUR);
    check(p.light() == Light.DIM, "resume after missed day starts a fresh interval");
    p.sleep();
    NightPolicy restarted = new NightPolicy(p.mode, p.enabled, p.start, p.end);
    check(restarted.refresh(EVENING, true, 0) == 90_000 && restarted.light() == Light.DIM,
        "never restore a black boot");
  }

  private static void daylightSaving() {
    ZonedDateTime gap = ZonedDateTime.parse("2025-03-09T01:59:59-05:00[America/New_York]");
    NightPolicy p = new NightPolicy(Mode.AUTOMATIC, true, 150, 240);
    check(p.refresh(gap, true, 0) == 1_000, "wake at gap before skipped start");
    p.refresh(gap.plusSeconds(1), true, 1_000);
    check(p.light() == Light.DIM, "03:00 inside interval after gap");
    ZonedDateTime fold = ZonedDateTime.parse("2025-11-02T01:59:59-04:00[America/New_York]");
    p = new NightPolicy(Mode.AUTOMATIC, true, 75, 105);
    check(p.refresh(fold, true, 0) == 1_000, "wake at fold before next day's start");
    check(p.refresh(fold.plusSeconds(1), true, 1_000) == 15 * 60_000, "repeated local hour");
    p.refresh(fold.plusSeconds(901), true, 901_000);
    check(p.light() == Light.DIM, "second occurrence of 01:15");
  }

  private static void manualAndBrightness() {
    NightPolicy normal = new NightPolicy(Mode.NORMAL, true, 0, 23 * 60);
    check(normal.refresh(EVENING, true, 0) == NightPolicy.NEVER && normal.windowBrightness(0) == -1f,
        "normal override uses system brightness");
    check(normal.windowBrightness(73) == 0.73f, "custom level in normal mode");
    normal.sleep();
    check(normal.windowBrightness(1) > 0 && normal.windowBrightness(1) < 0.01f, "minimum black level");
    normal.beginTouch();
    check(normal.endTouch(true, 100) && normal.light() == Light.DIM, "manual sleep wakes dim");
    check(normal.windowBrightness(1) == 0.01f && normal.windowBrightness(73) == 0.05f,
        "wake caps brightness at the lower of custom and dim");
    NightPolicy dim = new NightPolicy(Mode.DIM, true, 0, 23 * 60);
    dim.refresh(EVENING, false, 0);
    check(dim.windowBrightness(0) == 0.05f, "manual dim without a trusted clock");
    dim.sleep();
    NightPolicy restored = new NightPolicy(dim.mode, dim.enabled, dim.start, dim.end);
    restored.refresh(NOON, true, 0);
    check(restored.light() == Light.DIM && restored.windowBrightness(2) == 0.02f,
        "manual dim preference survives restart, not sleep");
  }

  private static void check(boolean condition, String description) {
    if (!condition) throw new AssertionError(description);
  }
}
