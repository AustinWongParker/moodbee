// Today page: the three check-ins (morning, afternoon, night). Placeholder until logging is built.
import { session } from "../layout.js";

const user = await session;
const today = new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });
document.getElementById("today-date").textContent = user?.email ? `${today}. Signed in as ${user.email}.` : today;
