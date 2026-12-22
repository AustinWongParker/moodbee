// Offline page: try the page again by hand, or by itself as soon as the connection comes back.
const retry = document.getElementById("offline-retry");
const status = document.getElementById("offline-status");

function reload() {
  status.textContent = "Trying again…";
  location.reload();
}

retry.addEventListener("click", reload);
window.addEventListener("online", reload);
if (!navigator.onLine) status.textContent = "Waiting for a connection…";
