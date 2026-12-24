// Home's cards can be folded down to their title or hidden, so the page isn't overwhelming. Each card is a
// <section data-module="key"> with an <h2>. The choice is kept in this browser (localStorage), not the account.
const KEY = "moodbee.home.cards";

function load() {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) || "{}");
    return saved && typeof saved === "object" ? saved : {};
  } catch {
    return {};
  }
}

function save(state) {
  try {
    localStorage.setItem(KEY, JSON.stringify(state));
  } catch { /* private mode: the choice lasts this visit */ }
}

function button(text, label, onclick) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "dash-module__tool";
  b.textContent = text;
  b.title = label;
  b.setAttribute("aria-label", label);
  b.addEventListener("click", onclick);
  return b;
}

export function setUpModules() {
  const state = load();
  const tray = document.getElementById("dash-hidden");
  const modules = [...document.querySelectorAll("[data-module]")].map((section) => {
    const heading = section.querySelector("h2");
    const name = heading.textContent.trim();
    // Title row: the heading and the two buttons. Everything else in the card is folded away.
    const row = document.createElement("div");
    row.className = "dash-module__title-row";
    heading.replaceWith(row);
    const tools = document.createElement("div");
    tools.className = "dash-module__tools";
    row.append(heading, tools);
    for (let node = row; node !== section; node = node.parentElement) {
      for (const sib of node.parentElement.children) if (sib !== node) sib.classList.add("dash-module__away");
    }
    const mod = { key: section.dataset.module, section, name, tools };
    mod.fold = button("", "", () => set(mod, state[mod.key] === "folded" ? null : "folded"));
    mod.fold.setAttribute("aria-controls", section.id || "");
    tools.append(mod.fold, button("\u00d7", `Hide ${name}`, () => set(mod, "off")));
    return mod;
  });

  function set(mod, value, focus = true) {
    if (value) state[mod.key] = value;
    else delete state[mod.key];
    save(state);
    draw();
    if (!focus) return;
    if (value === "off") tray.querySelector("button")?.focus();
    else mod.fold.focus();
  }

  function draw() {
    for (const m of modules) {
      const folded = state[m.key] === "folded";
      m.section.classList.toggle("dash-module--folded", folded);
      m.section.classList.toggle("dash-module--off", state[m.key] === "off");
      m.fold.textContent = folded ? "+" : "\u2212";
      m.fold.title = folded ? `Show ${m.name}` : `Fold ${m.name} to its title`;
      m.fold.setAttribute("aria-label", m.fold.title);
      m.fold.setAttribute("aria-expanded", String(!folded));
    }
    const off = modules.filter((m) => state[m.key] === "off");
    tray.replaceChildren();
    tray.hidden = !off.length;
    if (!off.length) return;
    const title = document.createElement("span");
    title.className = "dash-hidden__title";
    title.textContent = "Hidden cards:";
    tray.append(title);
    for (const m of off) {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "dash-hidden__chip";
      chip.textContent = `+ ${m.name}`;
      chip.setAttribute("aria-label", `Show ${m.name} again`);
      chip.addEventListener("click", () => set(m, null));
      tray.append(chip);
    }
  }
  draw();
}
