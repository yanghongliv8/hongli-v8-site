(function () {
  'use strict';

  var dataEl = document.getElementById('k-history-chart-data');
  var canvas = document.getElementById('k-history-chart-canvas');
  var tooltip = document.getElementById('k-history-chart-tooltip');
  if (!dataEl || !canvas || !tooltip) return;

  var data;
  try {
    data = JSON.parse(dataEl.textContent || '{}');
  } catch (err) {
    return;
  }
  var dates = data.dates || [];
  var series = data.series || [];
  var guides = data.guides || [];
  if (!dates.length || !series.length) return;

  var stamps = dates.map(function (value) {
    var parts = value.split('-').map(Number);
    return Date.UTC(parts[0], parts[1] - 1, parts[2]);
  });
  var rangeDays = { '1m': 30, '3m': 90, '6m': 180, '1y': 365 };
  var activeRange = data.default_range || '1y';
  var rangeButtons = Array.prototype.slice.call(
    document.querySelectorAll('[data-k-chart-range]')
  );
  var currentStart = 0;
  var currentEnd = dates.length - 1;
  var hoverIndex = -1;
  var layout = null;
  var scale = null;
  var chartFont = '11px "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif';
  var guideFont = '10px "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif';

  function applyRange(range) {
    activeRange = range || 'all';
    var n = dates.length;
    if (activeRange === 'all' || !rangeDays[activeRange]) {
      currentStart = 0;
      currentEnd = n - 1;
    } else {
      var cutoff = stamps[n - 1] - rangeDays[activeRange] * 86400000;
      var start = 0;
      while (start < n - 1 && stamps[start] < cutoff) start += 1;
      currentStart = start;
      currentEnd = n - 1;
    }
    if (currentStart > currentEnd) currentStart = currentEnd;
    hoverIndex = -1;
    hideTooltip();
    updateRangeButtons();
    draw();
  }

  function updateRangeButtons() {
    rangeButtons.forEach(function (button) {
      var active = button.getAttribute('data-k-chart-range') === activeRange;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
  }

  function hideTooltip() {
    tooltip.hidden = true;
    tooltip.innerHTML = '';
  }

  function formatValue(value, unit) {
    var number = Number(value);
    if (!isFinite(number)) return '—';
    if (unit === '%') return number.toFixed(2) + '%';
    if (unit === 'x') return number.toFixed(3);
    return number.toFixed(2);
  }

  function niceStep(raw) {
    if (!(raw > 0) || !isFinite(raw)) return 0.05;
    var exponent = Math.floor(Math.log(raw) / Math.LN10);
    var fraction = raw / Math.pow(10, exponent);
    var nice = fraction <= 1 ? 1 : fraction <= 2 ? 2 : fraction <= 5 ? 5 : 10;
    return nice * Math.pow(10, exponent);
  }

  function computeScale() {
    var lows = [];
    var highs = [];
    for (var s = 0; s < series.length; s += 1) {
      var values = series[s].values || [];
      for (var i = currentStart; i <= currentEnd; i += 1) {
        var number = Number(values[i]);
        if (!isFinite(number)) continue;
        lows.push(number);
        highs.push(number);
      }
    }
    guides.forEach(function (guide) {
      var value = Number(guide.value);
      if (isFinite(value)) {
        lows.push(value);
        highs.push(value);
      }
    });
    var low = lows.length ? Math.min.apply(null, lows) : 0;
    var high = highs.length ? Math.max.apply(null, highs) : 0.4;
    if (!isFinite(low) || !isFinite(high)) {
      low = 0;
      high = 0.4;
    }
    if (high - low < 0.005) {
      low = Math.max(0, low - 0.05);
      high += 0.05;
    }
    var padding = (high - low) * 0.12;
    low = Math.max(0, low - padding);
    high += padding;
    var step = niceStep((high - low) / 4);
    var min = Math.floor(low / step) * step;
    var max = Math.ceil(high / step) * step;
    if (max <= min) max = min + step;
    return { min: min, max: max, step: step };
  }

  function buildLayout(width, height) {
    var compact = width < 520;
    var left = compact ? 38 : 46;
    var right = compact ? 8 : 14;
    var top = 18;
    var bottom = 32;
    return {
      width: width,
      height: height,
      left: left,
      right: right,
      top: top,
      bottom: bottom,
      plotW: Math.max(1, width - left - right),
      plotH: Math.max(1, height - top - bottom)
    };
  }

  function xFor(localIndex, count) {
    if (!layout) return 0;
    if (count <= 1) return layout.left + layout.plotW / 2;
    return layout.left + (localIndex / (count - 1)) * layout.plotW;
  }

  function yFor(value) {
    if (!layout || !scale) return 0;
    var bounded = Math.max(scale.min, Math.min(scale.max, Number(value)));
    return layout.top + ((scale.max - bounded) / (scale.max - scale.min)) * layout.plotH;
  }

  function setTooltip(index) {
    var date = dates[index];
    var rows = series.map(function (item) {
      var value = item.values[index];
      return '<div class="chart-tooltip-row">' +
        '<span><i style="background:' + item.color + '"></i>' + item.label + '</span>' +
        '<span>' + formatValue(value, item.unit) + '</span>' +
        '</div>';
    }).join('');
    guides.forEach(function (guide) {
      rows += '<div class="chart-tooltip-row">' +
        '<span><i style="background:' + guide.color + '"></i>' + guide.label + '</span>' +
        '<span>' + formatValue(guide.value, 'x') + '</span>' +
        '</div>';
    });
    tooltip.innerHTML = '<b>' + date + '</b>' + rows;
    tooltip.hidden = false;
    var count = currentEnd - currentStart + 1;
    var local = index - currentStart;
    var pointX = xFor(local, count);
    var boxWidth = tooltip.offsetWidth || 180;
    var left = pointX + 12;
    if (left + boxWidth > layout.width) left = Math.max(4, pointX - boxWidth - 12);
    tooltip.style.left = left + 'px';
    tooltip.style.top = '10px';
  }

  function ticksForScale() {
    var result = [];
    var value = scale.min;
    var guard = 0;
    while (value <= scale.max + scale.step * 0.25 && guard < 20) {
      result.push(value);
      value += scale.step;
      guard += 1;
    }
    return result;
  }

  function drawTicks() {
    if (!layout || !scale) return;
    var ctx = canvas.getContext('2d');
    var digits = scale.step < 0.1 ? 2 : 2;
    ctx.save();
    ctx.font = chartFont;
    ctx.lineWidth = 1;
    ctx.strokeStyle = 'rgba(28, 42, 72, .09)';
    ctx.fillStyle = '#98a1b2';
    ctx.textAlign = 'right';
    ctx.textBaseline = 'middle';
    ticksForScale().forEach(function (value) {
      var y = yFor(value);
      ctx.beginPath();
      ctx.moveTo(layout.left, y + 0.5);
      ctx.lineTo(layout.left + layout.plotW, y + 0.5);
      ctx.stroke();
      ctx.fillText(value.toFixed(digits), layout.left - 6, y);
    });
    ctx.restore();
  }

  function drawDateTicks() {
    if (!layout) return;
    var ctx = canvas.getContext('2d');
    var count = currentEnd - currentStart + 1;
    if (count <= 0) return;
    var maxTicks = Math.max(2, Math.min(7, Math.floor(layout.plotW / 78)));
    var ticks = [];
    if (count <= maxTicks) {
      for (var i = 0; i < count; i += 1) ticks.push(i);
    } else {
      for (var k = 0; k < maxTicks; k += 1) {
        var idx = Math.round((k / (maxTicks - 1)) * (count - 1));
        if (ticks.indexOf(idx) === -1) ticks.push(idx);
      }
    }
    var spanDays = (stamps[currentEnd] - stamps[currentStart]) / 86400000;
    ctx.save();
    ctx.font = chartFont;
    ctx.fillStyle = '#98a1b2';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    ticks.forEach(function (local) {
      var globalIndex = currentStart + local;
      var label = spanDays > 400 ? dates[globalIndex].slice(0, 7) : dates[globalIndex].slice(5);
      ctx.fillText(label, xFor(local, count), layout.top + layout.plotH + 9);
    });
    ctx.restore();
  }

  function drawGuides() {
    if (!layout || !scale) return;
    var ctx = canvas.getContext('2d');
    ctx.save();
    ctx.font = guideFont;
    ctx.textAlign = 'right';
    ctx.textBaseline = 'bottom';
    guides.forEach(function (guide) {
      var value = Number(guide.value);
      if (!isFinite(value)) return;
      var y = yFor(value);
      ctx.strokeStyle = guide.color;
      ctx.lineWidth = 1;
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(layout.left, y + 0.5);
      ctx.lineTo(layout.left + layout.plotW, y + 0.5);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = guide.color;
      ctx.fillText(
        guide.label + ' ' + formatValue(value, 'x'),
        layout.left + layout.plotW - 3,
        Math.max(layout.top + 11, y - 3)
      );
    });
    ctx.restore();
  }

  function markerRadius(count) {
    if (count <= 140) return 2.1;
    if (count <= 420) return 1.5;
    if (count <= 900) return 1.15;
    return 0.95;
  }

  function drawSeries() {
    if (!layout) return;
    var ctx = canvas.getContext('2d');
    var count = currentEnd - currentStart + 1;
    if (count <= 0) return;
    var radius = markerRadius(count);
    series.forEach(function (item) {
      var values = item.values || [];
      ctx.save();
      ctx.strokeStyle = item.color;
      ctx.fillStyle = item.color;
      ctx.lineWidth = item.key === 'k' ? 2.0 : 1.5;
      ctx.lineJoin = 'round';
      ctx.lineCap = 'round';
      if (count > 1) {
        ctx.beginPath();
        var started = false;
        for (var i = currentStart; i <= currentEnd; i += 1) {
          var value = Number(values[i]);
          if (!isFinite(value)) continue;
          var x = xFor(i - currentStart, count);
          var y = yFor(value);
          if (!started) {
            ctx.moveTo(x, y);
            started = true;
          } else {
            ctx.lineTo(x, y);
          }
        }
        if (started) ctx.stroke();
      }
      for (var j = currentStart; j <= currentEnd; j += 1) {
        var markerValue = Number(values[j]);
        if (!isFinite(markerValue)) continue;
        ctx.beginPath();
        ctx.arc(xFor(j - currentStart, count), yFor(markerValue), radius, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();
    });
  }

  function drawHover() {
    if (!layout || hoverIndex < 0 || hoverIndex < currentStart || hoverIndex > currentEnd) {
      return;
    }
    var ctx = canvas.getContext('2d');
    var count = currentEnd - currentStart + 1;
    var local = hoverIndex - currentStart;
    var x = xFor(local, count);
    ctx.save();
    ctx.strokeStyle = 'rgba(23, 32, 51, .22)';
    ctx.lineWidth = 1;
    ctx.setLineDash([4, 4]);
    ctx.beginPath();
    ctx.moveTo(x, layout.top);
    ctx.lineTo(x, layout.top + layout.plotH);
    ctx.stroke();
    ctx.setLineDash([]);
    series.forEach(function (item) {
      var value = Number(item.values[hoverIndex]);
      if (!isFinite(value)) return;
      ctx.beginPath();
      ctx.fillStyle = item.color;
      ctx.arc(x, yFor(value), 4, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = 'rgba(255, 255, 255, .95)';
      ctx.lineWidth = 1.5;
      ctx.stroke();
    });
    ctx.restore();
    setTooltip(hoverIndex);
  }

  function draw() {
    var rect = canvas.getBoundingClientRect();
    var cssWidth = rect.width || 320;
    var cssHeight = rect.height || 320;
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(cssWidth * dpr);
    canvas.height = Math.round(cssHeight * dpr);
    var ctx = canvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cssWidth, cssHeight);
    layout = buildLayout(cssWidth, cssHeight);
    scale = computeScale();
    drawTicks();
    drawDateTicks();
    drawGuides();
    drawSeries();
    if (hoverIndex >= 0) {
      drawHover();
    } else {
      hideTooltip();
    }
  }

  function indexFromEvent(event) {
    if (!layout) return -1;
    var rect = canvas.getBoundingClientRect();
    var x = event.clientX - rect.left;
    if (x < 0 || x > rect.width) return -1;
    var count = currentEnd - currentStart + 1;
    if (count <= 1) return currentStart;
    var ratio = (x - layout.left) / layout.plotW;
    ratio = Math.max(0, Math.min(1, ratio));
    return currentStart + Math.round(ratio * (count - 1));
  }

  rangeButtons.forEach(function (button) {
    button.addEventListener('click', function () {
      applyRange(button.getAttribute('data-k-chart-range') || 'all');
    });
  });

  canvas.addEventListener('pointermove', function (event) {
    var index = indexFromEvent(event);
    if (index < 0) {
      if (hoverIndex !== -1) {
        hoverIndex = -1;
        hideTooltip();
        draw();
      }
      return;
    }
    if (index !== hoverIndex) {
      hoverIndex = index;
      draw();
    }
  });
  canvas.addEventListener('pointerdown', function (event) {
    var index = indexFromEvent(event);
    if (index >= 0) {
      hoverIndex = index;
      draw();
    }
  });
  canvas.addEventListener('pointerleave', function () {
    if (hoverIndex !== -1) {
      hoverIndex = -1;
      hideTooltip();
      draw();
    }
  });
  canvas.addEventListener('pointercancel', function () {
    hoverIndex = -1;
    hideTooltip();
    draw();
  });

  var resizeTimer = null;
  window.addEventListener('resize', function () {
    window.clearTimeout(resizeTimer);
    resizeTimer = window.setTimeout(function () {
      hoverIndex = -1;
      draw();
    }, 80);
  });

  applyRange(activeRange);
})();
