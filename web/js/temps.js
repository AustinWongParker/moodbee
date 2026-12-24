// Temperatures: the API sends Celsius; pages show Fahrenheit first, then Celsius ("45°F / 7°C").
export const toF = (c) => (c * 9) / 5 + 32;

// "45°F / 7°C", or "–" when there is no reading. `digits` decimals (0 = whole degrees).
export function bothTemps(c, digits = 0) {
  if (c === null || c === undefined) return "–";
  return `${toF(c).toFixed(digits)}°F / ${c.toFixed(digits)}°C`;
}
