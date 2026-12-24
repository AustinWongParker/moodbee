// An average of check-ins (1 mad to 5 great) is shown next to one of three faces, so a number like 3.6 reads at a
// glance: 3.1 to 5.0 is happy, 2.5 to 3.0 neutral, and anything under 2.5 upset. The band goes by the number as it
// is shown (one decimal), so "3.0" is always neutral and "3.1" always happy.
// Single check-ins keep their own five faces; this is only for averages.

export const AVERAGE_BANDS = [
  { min: 3.1, face: "happy4", word: "happy" },
  { min: 2.5, face: "neutral3", word: "neutral" },
  { min: -Infinity, face: "upset2", word: "upset" },
];

export function averageBand(avg) {
  const shown = Math.round(avg * 10) / 10;
  return AVERAGE_BANDS.find((b) => shown >= b.min);
}

// The band's face: at a fixed size, or with none sized in CSS (.avg-face: a little bigger than the text beside it).
export function averageFace(avg, size) {
  const img = document.createElement("img");
  img.src = `/img/${averageBand(avg).face}.png`;
  img.alt = "";
  if (size) {
    img.className = "dash-face";
    img.width = size;
    img.height = size;
  } else {
    img.className = "avg-face";
  }
  return img;
}

// "[face] 3.6", or "[face] 3.6 happy" with words, as one piece that doesn't break across lines.
// Screen readers hear the word even when it isn't shown, since the face itself is silent.
export function averageWithFace(avg, { words = false } = {}) {
  const span = document.createElement("span");
  span.className = "avg";
  const band = averageBand(avg);
  span.append(averageFace(avg), `${avg.toFixed(1)}${words ? ` ${band.word}` : ""}`);
  if (!words) {
    const hidden = document.createElement("span");
    hidden.className = "visually-hidden";
    hidden.textContent = ` (${band.word})`;
    span.append(hidden);
  }
  return span;
}
