/* 地區簡介頁的篩選：狀態（body[data-f]，intro.css 隱藏）＋類型（body[data-t]，這裡逐張卡切換）。兩種可同時用，不存 localStorage。 */
(function () {
  var body = document.body;
  function pick(sel, attr) {
    var btns = document.querySelectorAll(sel);
    btns.forEach(function (b) {
      b.addEventListener('click', function () {
        btns.forEach(function (x) { x.classList.toggle('is-on', x === b); });
        var v = b.dataset[attr];
        if (v === 'all') body.removeAttribute('data-' + attr); else body.setAttribute('data-' + attr, v);
        refresh();
      });
    });
  }
  // 類型用 JS 隱藏（類型名稱是資料，沒法預先寫進 CSS）；分類標題在底下的卡片全被藏起來時跟著藏
  function refresh() {
    var t = body.getAttribute('data-t');
    document.querySelectorAll('.in-card').forEach(function (c) { c.hidden = !!t && c.dataset.ty !== t; });
    // 先全部顯示再量：上一輪藏起來的格子量不到卡片，會一直藏下去
    document.querySelectorAll('.in-grid, .in-cat').forEach(function (e) { e.hidden = false; });
    document.querySelectorAll('.in-grid').forEach(function (g) {
      var cards = g.querySelectorAll('.in-card');
      if (!cards.length) return;
      var any = Array.prototype.some.call(cards, function (c) { return c.offsetParent !== null; });
      g.hidden = !any;
      var h = g.previousElementSibling;
      if (h && h.classList.contains('in-cat')) h.hidden = !any;
    });
  }
  pick('.in-filter[data-f]', 'f');
  pick('.in-type[data-t]', 't');
})();
