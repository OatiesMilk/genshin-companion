(function () {
  try {
    var saved = localStorage.getItem("genshin-companion-theme");
    var theme = saved === "light" ? "light" : "dark";
    var root = document.documentElement;
    root.classList.remove("dark", "light");
    root.classList.add(theme);
  } catch (e) {}
})();
