document.addEventListener("click", function (e) {
  var b = e.target.closest("[data-confirm]");
  if (b && !confirm(b.getAttribute("data-confirm"))) e.preventDefault();
  if (e.target.id === "menu-btn") document.getElementById("sidebar").classList.toggle("open");
});
// Chart helper with loading / empty / error states
window.mmChart = function (id, url, build) {
  var box = document.getElementById(id).parentNode, st = document.createElement("div");
  st.className = "state"; st.textContent = "Loading..."; box.appendChild(st);
  fetch(url, { credentials: "same-origin" }).then(function (r) { if (!r.ok) throw 0; return r.json(); }).then(function (d) {
    var cfg = build(d);
    if (!cfg) { st.textContent = "No data yet for this period."; return; }
    st.remove();
    var dark = document.documentElement.getAttribute("data-theme") === "dark";
    Chart.defaults.color = dark ? "#a6b8ae" : "#52645b";
    new Chart(document.getElementById(id), cfg);
  }).catch(function () { st.textContent = "Could not load the chart."; });
};
