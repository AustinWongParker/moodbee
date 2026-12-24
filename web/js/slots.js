// Which check-in a moment belongs to. Used by Today and Home, so they always agree.
//
//   Morning    4:00am - 11:59am
//   Afternoon 12:00pm -  5:00pm
//   Night      5:01pm -  3:59am (the night carries past midnight: 2am on the 24th is the 23rd's night)
//
// Pass the account's time zone (user.timezone): the server decides "today" in that zone, so the page must read the
// clock there too, or a device set to another zone would show the wrong part of the day or the wrong day.
// Without one, the device's own clock is used.

const MORNING_START = 4 * 60;     // 4:00am, in minutes after midnight
const AFTERNOON_START = 12 * 60;  // 12:00pm
const AFTERNOON_END = 17 * 60;    // 5:00pm is still afternoon; 5:01pm is night

const formats = new Map();

// Minutes after midnight, on the clock of timeZone (or the device's).
function minutesOfDay(when, timeZone) {
  if (!timeZone) return when.getHours() * 60 + when.getMinutes();
  let format = formats.get(timeZone);
  if (!format) {
    try {
      format = new Intl.DateTimeFormat("en-GB", { timeZone, hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
    } catch {
      format = null;  // a zone this browser doesn't know: fall back to the device's clock
    }
    formats.set(timeZone, format);
  }
  if (!format) return when.getHours() * 60 + when.getMinutes();
  const parts = Object.fromEntries(format.formatToParts(when).map((p) => [p.type, p.value]));
  return (Number(parts.hour) % 24) * 60 + Number(parts.minute);
}

export function slotAt(when = new Date(), timeZone = null) {
  const minutes = minutesOfDay(when, timeZone);
  if (minutes >= MORNING_START && minutes < AFTERNOON_START) return "morning";
  if (minutes >= AFTERNOON_START && minutes <= AFTERNOON_END) return "afternoon";
  return "night";
}

// True from midnight to 3:59am, when the current check-in is the previous day's night.
export function isLateNight(when = new Date(), timeZone = null) {
  return minutesOfDay(when, timeZone) < MORNING_START;
}

export const deviceTimeZone = () => {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || null;
  } catch {
    return null;
  }
};
