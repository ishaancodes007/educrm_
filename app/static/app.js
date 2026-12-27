// C calls the open student; after a call, 1 to 5 save its outcome. Typing in a
// field is left alone.
document.addEventListener("keydown", (event) => {
  if (event.ctrlKey || event.altKey || event.metaKey || event.repeat) return;
  if (event.target.closest("input, select, textarea")) return;
  document.querySelector(`button[data-key="${CSS.escape(event.key.toLowerCase())}"]`)?.click();
});

// Pop-ups for new notifications, only if the person allowed them on this computer.
// They never name a student: other people can see the screen.
let unread = Number(document.getElementById("bell")?.dataset.unread ?? 0);
document.addEventListener("htmx:load", (event) => {
  if (event.target.id !== "bell") return;
  const now = Number(event.target.dataset.unread);
  if (now > unread && window.Notification?.permission === "granted") {
    new Notification("EduCRM", { body: "You have a new notification.", tag: "educrm" });
  }
  unread = now;
});
const popups = document.getElementById("popups");
if (popups && window.Notification) {
  const show = () => {
    popups.hidden = Notification.permission === "denied";
    if (Notification.permission !== "granted") return;
    document.getElementById("popups-allow").hidden = true;
    document.getElementById("popups-text").textContent =
      "Pop-ups are on for this computer. You can turn them off in the browser's site settings.";
  };
  show();
  document.getElementById("popups-allow").addEventListener("click", () =>
    Notification.requestPermission().then(show));
}
