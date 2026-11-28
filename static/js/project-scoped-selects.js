// In forms with a Project select, hide options of other selects (milestone, sprint) that belong
// to a different project. Options carry data-project; the server also rejects mismatches.
(function () {
  function apply(projectSelect) {
    var form = projectSelect.form;
    if (!form) return;
    form.querySelectorAll("select").forEach(function (select) {
      var scoped = Array.prototype.some.call(select.options, function (o) { return o.dataset.project; });
      if (!scoped) return;
      Array.prototype.forEach.call(select.options, function (o) {
        var show = !o.dataset.project || !projectSelect.value || o.dataset.project === projectSelect.value;
        o.hidden = !show;
        o.disabled = !show;
      });
      var current = select.options[select.selectedIndex];
      if (current && current.disabled) select.value = "";
    });
  }

  function applyAll(root) {
    root.querySelectorAll('select[name="project"]').forEach(apply);
  }

  document.addEventListener("change", function (e) {
    if (e.target.matches && e.target.matches('select[name="project"]')) apply(e.target);
  });
  // The forms arrive inside the HTMX modal, so run once the content has been swapped in.
  document.body.addEventListener("htmx:afterSwap", function (e) { applyAll(e.detail.target); });
  applyAll(document);
})();
