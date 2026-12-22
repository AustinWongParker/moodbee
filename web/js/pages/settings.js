// Settings page: account actions (sign out, sign out everywhere, export, delete).
import { api } from "../api.js";
import { session } from "../layout.js";

const errorBox = document.getElementById("settings-error");
const status = document.getElementById("status");

function fail(err) {
  errorBox.textContent = err.message;
  errorBox.scrollIntoView({ block: "center" });
}

const user = await session;
if (user) document.getElementById("account-email").textContent = user.email;

document.getElementById("signout").addEventListener("click", async () => {
  try {
    await api.post("/auth/signout");
    location.assign("/");
  } catch (err) {
    fail(err);
  }
});

document.getElementById("signout-everywhere").addEventListener("click", async () => {
  try {
    await api.post("/auth/signout-everywhere");
    location.assign("/signin");
  } catch (err) {
    fail(err);
  }
});

const confirmBox = document.getElementById("delete-confirm");
const word = document.getElementById("delete-word");

document.getElementById("delete-start").addEventListener("click", () => {
  confirmBox.hidden = false;
  word.value = "";
  word.focus();
});

document.getElementById("delete-cancel").addEventListener("click", () => {
  confirmBox.hidden = true;
  document.getElementById("delete-start").focus();
});

document.getElementById("delete-yes").addEventListener("click", async () => {
  if (word.value.trim() !== "DELETE") {
    word.setAttribute("aria-invalid", "true");
    status.textContent = "Type DELETE to confirm.";
    word.focus();
    return;
  }
  try {
    await api.delete("/me", { confirm: true });
    location.assign("/");
  } catch (err) {
    fail(err);
  }
});
