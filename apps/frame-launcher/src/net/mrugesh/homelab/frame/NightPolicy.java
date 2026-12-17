package net.mrugesh.homelab.frame;

import java.time.LocalDate;
import java.time.ZonedDateTime;
import java.time.zone.ZoneOffsetTransition;
import java.util.Objects;

// Wall time selects a local interval. Only monotonic elapsed time measures inactivity.
final class NightPolicy {
  enum Mode { AUTOMATIC, NORMAL, DIM }
  enum Light { NORMAL, DIM, SLEEP }

  static final int DEFAULT_START = 22 * 60;
  static final int DEFAULT_END = 7 * 60;
  static final long IDLE_MS = 90_000;
  static final long NEVER = Long.MAX_VALUE;

  final Mode mode;
  final boolean enabled;
  final int start;
  final int end;

  private LocalDate quietSince;
  private long idleAt;
  private boolean sleeping;
  private boolean wokeDim;
  private boolean touching;
  private boolean waking;

  NightPolicy(Mode mode, boolean enabled, int start, int end) {
    this.mode = mode;
    this.enabled = enabled;
    this.start = start;
    this.end = end;
  }

  Light light() {
    if (sleeping) return Light.SLEEP;
    return mode == Mode.DIM || quietSince != null || wokeDim ? Light.DIM : Light.NORMAL;
  }

  // Zero selects system brightness. Keep even the black window above hardware power-off.
  float windowBrightness(int percent) {
    if (sleeping) return 1f / 255f;
    if (light() == Light.DIM) return percent == 0 ? 0.05f : Math.min(percent, 5) / 100f;
    return percent == 0 ? -1f : percent / 100f;
  }

  // Returns the delay to the next one-shot callback, not a polling interval.
  long refresh(ZonedDateTime now, boolean clockValid, long elapsed) {
    long delay = NEVER;
    LocalDate night = null;
    if (mode == Mode.AUTOMATIC && enabled && start != end && clockValid) {
      int minute = now.getHour() * 60 + now.getMinute();
      boolean quiet = start < end ? minute >= start && minute < end
          : minute >= start || minute < end;
      if (quiet) {
        night = now.toLocalDate();
        if (minute < start) night = night.minusDays(1);
      }

      // A gap can skip an endpoint; a fold can repeat one. Re-evaluate at the
      // offset change before relying on the next endpoint at today's offset.
      long target = (quiet ? end : start) * 60_000L;
      long localMillis = now.toLocalTime().toNanoOfDay() / 1_000_000;
      delay = Math.floorMod(target - localMillis, 86_400_000L);
      ZoneOffsetTransition change = now.getZone().getRules().nextTransition(now.toInstant());
      if (change != null) {
        delay = Math.min(delay, change.getInstant().toEpochMilli() - now.toInstant().toEpochMilli());
      }
    }

    // A resumed activity may have missed both morning and the next evening.
    if (!Objects.equals(night, quietSince)) {
      if (quietSince != null && !waking) sleeping = false;
      quietSince = night;
      wokeDim = false;
      idleAt = elapsed + IDLE_MS;
    }
    if (quietSince != null && !touching && !sleeping) {
      if (elapsed >= idleAt) sleeping = true;
      else delay = Math.min(delay, idleAt - elapsed);
    }
    return delay;
  }

  void sleep() {
    sleeping = true;
  }

  void beginTouch() {
    touching = true;
    waking = sleeping;
  }

  boolean consumingTouch() {
    return waking;
  }

  boolean endTouch(boolean completed, long elapsed) {
    if (!touching) return false;
    boolean consumed = waking;
    if (waking && completed) {
      sleeping = false;
      wokeDim = true;
    }
    touching = false;
    waking = false;
    idleAt = elapsed + IDLE_MS;
    return consumed;
  }
}
