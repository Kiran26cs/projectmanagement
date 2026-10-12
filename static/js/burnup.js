// Burn-up chart: total scope (step line) vs done, drawn with Plotly.
// Data comes from Django via #burnup-data; colours are the validated categorical slots 1 and 2.
(function () {
  var holder = document.getElementById("burnup-data");
  var el = document.getElementById("burnup-chart");
  if (!holder || !el || !window.Plotly) return;

  var data = JSON.parse(holder.textContent);
  var tokens = {
    scope: "#2a78d6", // categorical slot 1
    done: "#eb6834", // categorical slot 2
    ink: "#0b0b0b",
    inkSecondary: "#52514e",
    muted: "#898781",
    grid: "#e1e0d9",
    axis: "#c3c2b7",
    surface: "#fcfcfb",
  };
  var font = 'system-ui, -apple-system, "Segoe UI", sans-serif';

  function series(unit) {
    return unit === "points"
      ? { scope: data.scope_points, done: data.done_points, label: "points" }
      : { scope: data.scope, done: data.done, label: "items" };
  }

  function fillTable(s) {
    var body = document.getElementById("burnup-table");
    if (!body) return;
    body.innerHTML = "";
    for (var i = data.dates.length - 1; i >= 0 && i > data.dates.length - 61; i--) {
      var row = body.insertRow();
      row.insertCell().textContent = data.dates[i];
      row.insertCell().textContent = s.scope[i];
      row.insertCell().textContent = s.done[i];
    }
  }

  function draw(unit) {
    var s = series(unit);
    var last = data.dates.length - 1;
    var hover = "%{y} " + s.label + "<extra>%{fullData.name}</extra>";
    var traces = [
      {
        x: data.dates, y: s.scope, name: "Total scope", mode: "lines",
        line: { color: tokens.scope, width: 2, shape: "hv" }, hovertemplate: hover,
      },
      {
        x: data.dates, y: s.done, name: "Done", mode: "lines",
        line: { color: tokens.done, width: 2 }, hovertemplate: hover,
      },
    ];
    var layout = {
      paper_bgcolor: tokens.surface,
      plot_bgcolor: tokens.surface,
      font: { family: font, size: 12, color: tokens.inkSecondary },
      margin: { l: 44, r: 96, t: 8, b: 56 },
      hovermode: "x unified",
      hoverlabel: { font: { family: font, color: tokens.ink }, bgcolor: tokens.surface, bordercolor: tokens.axis },
      showlegend: true,
      legend: { orientation: "h", x: 0, y: -0.2, font: { color: tokens.inkSecondary } },
      xaxis: {
        type: "date", showgrid: false, linecolor: tokens.axis, tickcolor: tokens.axis,
        tickfont: { color: tokens.muted }, showspikes: true, spikecolor: tokens.axis, spikethickness: 1,
        spikemode: "across", spikedash: "solid",
      },
      yaxis: {
        rangemode: "tozero", gridcolor: tokens.grid, zeroline: false, linecolor: "rgba(0,0,0,0)",
        tickfont: { color: tokens.muted }, title: { text: s.label, font: { color: tokens.muted } },
      },
      annotations: [
        { x: data.dates[last], y: s.scope[last], xanchor: "left", xshift: 8, showarrow: false,
          text: "Scope " + s.scope[last], font: { color: tokens.inkSecondary } },
        { x: data.dates[last], y: s.done[last], xanchor: "left", xshift: 8, showarrow: false,
          text: "Done " + s.done[last], font: { color: tokens.inkSecondary } },
      ],
    };
    window.Plotly.react(el, traces, layout, { displayModeBar: false, responsive: true });
    fillTable(s);
  }

  draw("items");
  document.querySelectorAll('input[name="burnup-unit"]').forEach(function (radio) {
    radio.addEventListener("change", function () { if (radio.checked) draw(radio.value); });
  });
})();
