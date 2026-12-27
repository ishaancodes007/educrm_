// "Ask about this course" fills in the form without losing what was typed. Without
// this script the same link reloads the page with the course chosen.
document.addEventListener("click", (event) => {
  const link = event.target.closest("[data-course]");
  if (!link) return;
  event.preventDefault();
  document.getElementById("course").value = link.dataset.course;
  document.getElementById("ask").scrollIntoView();
  document.querySelector("#ask input[name=name]").focus({ preventScroll: true });
});
