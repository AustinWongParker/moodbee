// Which check-in the device's local time belongs to. Used by Today and Home, so they always agree.
//
//   Morning    4:00am - 11:59am
//   Afternoon 12:00pm -  5:00pm
//   Night      5:01pm -  3:59am (the night carries past midnight: 2am on the 24th is the 23rd's night)

const MORNING_START = 4 * 60;     // 4:00am, in minutes after midnight
const AFTERNOON_START = 12 * 60;  // 12:00pm
const AFTERNOON_END = 17 * 60;    // 5:00pm is still afternoon; 5:01pm is night

export function slotAt(when = new Date()) {
  const minutes = when.getHours() * 60 + when.getMinutes();
  if (minutes >= MORNING_START && minutes < AFTERNOON_START) return "morning";
  if (minutes >= AFTERNOON_START && minutes <= AFTERNOON_END) return "afternoon";
  return "night";
}

// True from midnight to 3:59am, when the current check-in is the previous day's night.
export function isLateNight(when = new Date()) {
  return when.getHours() * 60 + when.getMinutes() < MORNING_START;
}
