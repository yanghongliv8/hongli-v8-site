(function () {
  'use strict';

  var dataEl = document.getElementById('position-model-data');
  var wInput = document.getElementById('position-w');
  var w0Input = document.getElementById('position-w0');
  var marker = document.getElementById('position-marker');
  var markerLabel = document.getElementById('position-marker-label');
  var decision = document.getElementById('position-decision');
  var readout = document.getElementById('position-readout');
  if (!dataEl || !wInput || !w0Input || !marker || !markerLabel || !decision) return;

  var data;
  try {
    data = JSON.parse(dataEl.textContent || '{}');
  } catch (err) {
    return;
  }

  var x1 = Number(data.x1);
  var x2 = Number(data.x2);
  var twoX1 = Number(data.two_x1);
  var gaugeMax = Number(data.gauge_max) || Math.max(twoX1 * 1.15, x2 * 1.15, 1);
  var kPaused = Boolean(data.k_paused);
  var code = String(data.code || '');
  var storagePrefix = 'hongli_v6.position.' + code + '.';

  function fmt(value, digits) {
    var number = Number(value);
    if (!isFinite(number)) return '—';
    return number.toFixed(digits === undefined ? 2 : digits);
  }

  function pct(value) {
    var number = Number(value);
    if (!isFinite(number)) return '—';
    return number.toFixed(2) + '%';
  }

  function loadSaved() {
    try {
      var savedW = window.localStorage.getItem(storagePrefix + 'w');
      var savedW0 = window.localStorage.getItem(storagePrefix + 'w0');
      if (savedW !== null && isFinite(Number(savedW))) wInput.value = savedW;
      if (savedW0 !== null && isFinite(Number(savedW0))) w0Input.value = savedW0;
    } catch (err) {
      /* localStorage may be unavailable in private contexts */
    }
  }

  function saveValues(w, w0) {
    try {
      window.localStorage.setItem(storagePrefix + 'w', String(w));
      window.localStorage.setItem(storagePrefix + 'w0', String(w0));
    } catch (err) {
      /* ignore storage failures */
    }
  }

  function classification(x) {
    if (x >= twoX1) {
      return {
        tone: 'forbidden',
        title: '禁区 · 2x1 翻倍区',
        hint: '达到 2x1，禁止加仓、禁止翻倍梭哈；优先减仓。'
      };
    }
    if (x >= x2) {
      return {
        tone: 'red',
        title: '红灯 · 越过盈亏边界 x2',
        hint: 'x ≥ x2：减仓，不加仓。'
      };
    }
    if (kPaused) {
      return {
        tone: 'yellow',
        title: '黄灯 · 暂停加仓（k≥1/3）',
        hint: '今日 k≥1/3 触发暂停加仓、只减不加；改小 w/w0 只会改变 x，不会解除这个暂停。'
      };
    }
    if (x > x1 + 0.05) {
      return {
        tone: 'orange',
        title: '橙灯 · 只持不加',
        hint: 'x 在 x1 与 x2 之间：只持有不加仓；反弹时减回 x1 附近。'
      };
    }
    if (x >= x1 - 0.05) {
      return {
        tone: 'yellow',
        title: '黄灯 · 最优持有 / 停加',
        hint: 'x ≈ x1：停止加仓，维持当前仓位。'
      };
    }
    return {
      tone: 'green',
      title: '绿灯 · 可分批加',
      hint: 'x 低于 x1：可按计划分批加，直到 x1 对应的仓位上限。'
    };
  }

  function refresh() {
    var w = parseFloat(wInput.value);
    var w0 = parseFloat(w0Input.value);
    if (!isFinite(w) || !isFinite(w0) || w < 0 || w0 <= 0) {
      decision.className = 'position-decision is-invalid';
      decision.innerHTML =
        '<span class="position-light"></span><div><b>请输入有效仓位</b>' +
        '<span>当前仓位 w ≥ 0，基准仓位 w0 &gt; 0；单位都是 %。</span></div>';
      marker.hidden = true;
      markerLabel.hidden = true;
      if (readout) {
        readout.innerHTML = '输入 w / w0 后自动计算当前 <b>x</b>、对应仓位和红绿灯。';
      }
      return;
    }

    var x = w / w0;
    var result = classification(x);
    decision.className = 'position-decision is-' + result.tone;
    decision.innerHTML =
      '<span class="position-light"></span><div><b>' + result.title + '</b>' +
      '<span>' + result.hint + '</span></div>';

    marker.hidden = false;
    markerLabel.hidden = false;
    var ratio = Math.max(0, Math.min(1, x / gaugeMax));
    marker.style.left = (ratio * 100).toFixed(3) + '%';
    markerLabel.textContent = 'x=' + x.toFixed(2);

    var capText = kPaused ? ' · k≥1/3，暂停加仓' : '';
    if (readout) {
      readout.innerHTML =
        '当前归一化仓位 <b>x = ' + fmt(w, 1) + ' / ' + fmt(w0, 1) +
        ' = ' + fmt(x, 2) + '</b>；按你的 w0 折算：' +
        'x1 最优/停加线 <b>' + pct(x1 * w0) + '</b>' +
        '，x2 盈亏/减仓线 <b>' + pct(x2 * w0) + '</b>' +
        '，2x1 禁区线 <b>' + pct(twoX1 * w0) + '</b>' + capText + '。';
    }
  }

  loadSaved();
  wInput.addEventListener('input', function () {
    saveValues(parseFloat(wInput.value), parseFloat(w0Input.value));
    refresh();
  });
  w0Input.addEventListener('input', function () {
    saveValues(parseFloat(wInput.value), parseFloat(w0Input.value));
    refresh();
  });
  refresh();
})();
