// Applied before first paint so no route flashes the wrong theme, and
// so the landing and sign-in screens (which sit outside AppShell) honour
// the user's choice too.
(function () {
  try {
    var stored = localStorage.getItem("irb-explorer-theme");
    var dark = stored ? stored === "dark"
      : window.matchMedia("(prefers-color-scheme: dark)").matches;
    if (dark) document.documentElement.classList.add("dark");
    var size = localStorage.getItem("irb-explorer-type-scale");
    if (size) document.documentElement.style.fontSize = size + "%";
  } catch (e) {}
})();

