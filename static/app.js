// Подсказки при вводе в строке поиска (запрос к /api/search)
(function () {
  var input = document.getElementById('q');
  var box = document.getElementById('suggest');
  if (!input || !box) return;
  var timer = null;

  function hide() { box.hidden = true; box.innerHTML = ''; }

  function show(items) {
    box.innerHTML = '';
    if (!items.length) { hide(); return; }
    items.forEach(function (it) {
      var li = document.createElement('li');
      var a = document.createElement('a');
      a.href = it.url;
      a.textContent = it.name;          // textContent: текст не выполняется как HTML
      var s = document.createElement('small');
      s.textContent = it.type;
      a.appendChild(s);
      li.appendChild(a);
      box.appendChild(li);
    });
    box.hidden = false;
  }

  input.addEventListener('input', function () {
    clearTimeout(timer);
    var q = input.value.trim();
    if (!q) { hide(); return; }
    timer = setTimeout(function () {
      fetch('/api/search?q=' + encodeURIComponent(q))
        .then(function (r) { return r.json(); })
        .then(show)
        .catch(hide);
    }, 150);
  });
  document.addEventListener('click', function (e) { if (!box.contains(e.target) && e.target !== input) hide(); });
})();
