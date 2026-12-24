// Donation link: shows every element with id="support" and fills [data-donate-link] when the server has a
// DONATION_URL (GET /api/meta, donation_url). Without one, the sections stay hidden.
import { api } from "./api.js";

export async function showDonation() {
  let url = null;
  try {
    ({ donation_url: url } = await api.get("/meta"));
  } catch {
    return; // no link is better than a broken one
  }
  if (typeof url !== "string" || !url.startsWith("https://")) return;
  for (const link of document.querySelectorAll("[data-donate-link]")) link.href = url;
  const section = document.getElementById("support");
  if (section) section.hidden = false;
}
