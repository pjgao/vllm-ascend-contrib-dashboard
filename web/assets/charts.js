// ECharts 封装：只负责把数据变成 option 并挂载，交互（tooltip / legend / dataZoom）由 ECharts 提供。
// 站点不联网，echarts.min.js 已放在 assets/vendor/ 下。
const Charts = (() => {
  const palette = ['#585bc7', '#008779', '#cf742c', '#9561c5', '#4b8b3b', '#b3541e', '#84929e'];
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

  const pending = [];
  const instances = [];
  let seq = 0;

  const dark = () => !!(window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);

  function mount(option, height = 280) {
    const id = 'chart-' + (seq++);
    pending.push({ id, option, height });
    return `<div class="chart" id="${id}" style="height:${height}px"></div>`;
  }

  function theme(option) {
    const isDark = dark();
    const text = isDark ? '#c9d3de' : '#415063';
    const line = isDark ? 'rgba(255,255,255,.14)' : 'rgba(20,40,70,.10)';
    const base = {
      backgroundColor: 'transparent',
      color: palette,
      textStyle: { color: text, fontFamily: 'inherit' },
      tooltip: Object.assign(
        { confine: true, backgroundColor: isDark ? '#1d2734' : '#fff', borderColor: line, textStyle: { color: text, fontSize: 12 } },
        option.tooltip || {}
      ),
      legend: Object.assign({ textStyle: { color: text }, icon: 'roundRect', itemWidth: 10, itemHeight: 10, top: 0 }, option.legend || {}),
      animationDuration: 320
    };
    const themed = Object.assign({}, option, base);
    if (themed.grid) themed.grid = Object.assign({ left: 44, right: 18, top: 34, bottom: 44, containLabel: false }, option.grid);
    for (const axis of ['xAxis', 'yAxis', 'radar', 'calendar']) {
      const apply = ax => {
        if (!ax) return ax;
        ax.axisLine = Object.assign({ lineStyle: { color: line } }, ax.axisLine || {});
        ax.axisLabel = Object.assign({ color: text, fontSize: 11 }, ax.axisLabel || {});
        if (ax.splitLine !== false) ax.splitLine = Object.assign({ lineStyle: { color: line, type: 'dashed' } }, ax.splitLine || {});
        return ax;
      };
      if (Array.isArray(themed[axis])) themed[axis] = themed[axis].map(apply);
      else if (themed[axis]) themed[axis] = apply(themed[axis]);
    }
    if (themed.visualMap && !Array.isArray(themed.visualMap)) {
      themed.visualMap.textStyle = { color: text };
    }
    return themed;
  }

  function flush() {
    // 视图切换会重建 DOM，先销毁旧实例
    while (instances.length) {
      const inst = instances.pop();
      try { inst.dispose(); } catch (e) { /* 容器已移除 */ }
    }
    const batch = pending.splice(0, pending.length);
    if (!window.echarts) {
      document.querySelectorAll('.chart').forEach(el => {
        el.innerHTML = '<p class="muted" style="padding:12px">图表库未加载，请确认 assets/vendor/echarts.min.js 存在</p>';
      });
      document.body.dataset.charts = '0';
      return;
    }
    for (const item of batch) {
      const el = document.getElementById(item.id);
      if (!el) continue;
      const inst = echarts.init(el, null, { renderer: 'canvas' });
      inst.setOption(theme(item.option), true);
      instances.push(inst);
    }
    document.body.dataset.charts = String(instances.length);
  }

  function resize() {
    instances.forEach(inst => { try { inst.resize(); } catch (e) { /* ignore */ } });
  }
  window.addEventListener('resize', () => { clearTimeout(resize.t); resize.t = setTimeout(resize, 120); });

  const sum = a => a.reduce((n, v) => n + (v ?? 0), 0);

  function line(labels, series, opts = {}) {
    const data = series.map((s, i) => ({
      name: s.name, type: 'line', smooth: !!opts.smooth, symbol: 'none',
      data: s.values, connectNulls: false,
      lineStyle: { width: 2, color: s.color || palette[i % palette.length] },
      itemStyle: { color: s.color || palette[i % palette.length] },
      emphasis: { focus: 'series' }
    }));
    if (opts.movingAverage) {
      for (const s of series) {
        data.push({
          name: s.name + ' · 均值', type: 'line', smooth: true, symbol: 'none',
          data: movingAverage(s.values, opts.period || 3),
          lineStyle: { width: 1.5, type: 'dashed', color: s.color || palette[0] },
          itemStyle: { color: s.color || palette[0] }, emphasis: { focus: 'series' }
        });
      }
    }
    return mount({
      tooltip: { trigger: 'axis' },
      legend: { type: 'scroll' },
      grid: { bottom: 58 },
      xAxis: { type: 'category', data: labels, boundaryGap: false, axisLabel: { hideOverlap: true } },
      yAxis: { type: 'value', minInterval: 1 },
      dataZoom: [
        { type: 'inside', throttle: 60 },
        { type: 'slider', height: 14, bottom: 6, borderColor: 'transparent' }
      ],
      series: data
    }, opts.height || 280);
  }

  function bar(rows, opts = {}) {
    const max = opts.sharedMax || 0;
    return mount({
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
      legend: { show: false },
      grid: { left: 96, right: 28, top: 12, bottom: 18 },
      xAxis: { type: 'value', max: max || undefined, minInterval: 1 },
      yAxis: {
        type: 'category', inverse: true,
        data: rows.map(r => r.name), axisLabel: { width: 88, overflow: 'truncate' }
      },
      series: [{
        type: 'bar', barMaxWidth: 18,
        data: rows.map((r, i) => ({ value: r.value ?? 0, itemStyle: { color: r.color || palette[i % palette.length], borderRadius: [0, 3, 3, 0] } })),
        label: { show: true, position: 'right', color: 'inherit', fontSize: 11 }
      }]
    }, opts.height || Math.max(120, rows.length * 30 + 40));
  }

  function stacked(labels, series, opts = {}) {
    return mount({
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
      legend: { type: 'scroll' },
      grid: { bottom: 30 },
      xAxis: { type: 'category', data: labels, axisLabel: { hideOverlap: true } },
      yAxis: { type: 'value', minInterval: 1 },
      series: series.map((s, i) => ({
        name: s.name, type: 'bar', stack: 'total', barMaxWidth: 26,
        data: s.values, itemStyle: { color: s.color || palette[i % palette.length] }
      }))
    }, opts.height || 300);
  }

  // rows: [{name, values:[...]}]  cols: ['2026-01', ...]
  function heatmap(cols, rows, opts = {}) {
    const values = [];
    let max = 0;
    rows.forEach((r, y) => r.values.forEach((v, x) => {
      if (v == null) return;
      values.push([x, y, v]);
      if (v > max) max = v;
    }));
    return mount({
      tooltip: {
        formatter: p => `${esc(rows[p.value[1]].name)}<br>${esc(cols[p.value[0]])}<br><b>${p.value[2]}</b>`
      },
      grid: { left: 96, right: 28, top: 12, bottom: 56 },
      xAxis: { type: 'category', data: cols, splitArea: { show: true }, axisLabel: { hideOverlap: true } },
      yAxis: { type: 'category', data: rows.map(r => r.name), splitArea: { show: true }, axisLabel: { width: 88, overflow: 'truncate' } },
      visualMap: {
        min: 0, max: max || 1, calculable: true, orient: 'horizontal',
        left: 'center', bottom: 4, itemWidth: 12, itemHeight: 80,
        inRange: { color: ['#eef1f7', '#9fb0e8', '#5a63c8'] }
      },
      series: [{
        type: 'heatmap', data: values,
        label: { show: cols.length <= 8, fontSize: 10, color: 'inherit' },
        emphasis: { itemStyle: { shadowBlur: 6, shadowColor: 'rgba(0,0,0,.3)' } }
      }]
    }, opts.height || Math.max(180, rows.length * 40 + 90));
  }

  // days: {'2026-08-25': 3, ...}，按月份显示
  function calendar(days, range) {
    const keys = Object.keys(days).sort();
    const first = keys[0] || range[0];
    const last = keys[keys.length - 1] || range[1];
    const months = monthKeys(first, last);
    const data = keys.map(d => [d, days[d]]);
    const max = data.reduce((m, d) => Math.max(m, d[1]), 0) || 1;
    return mount({
      tooltip: { formatter: p => `${p.value[0]}<br><b>${p.value[1]}</b> 次提交` },
      visualMap: {
        min: 0, max, orient: 'horizontal', left: 'center', bottom: 0,
        itemWidth: 12, itemHeight: 70, inRange: { color: ['#eef1f7', '#9fb0e8', '#5a63c8'] }
      },
      calendar: months.map((m, i) => ({
        top: 40 + (i > 5 ? 150 : 0), left: 46 + (i % 6) * 152, width: 132, height: 118,
        range: m, cellSize: ['auto', 15],
        splitLine: { show: false },
        itemStyle: { borderWidth: 1 },
        yearLabel: { show: false },
        dayLabel: { firstDay: 1, nameMap: ['日', '一', '二', '三', '四', '五', '六'], fontSize: 10 },
        monthLabel: { show: true, fontSize: 11, position: 'start', align: 'left' }
      })),
      series: [{ type: 'heatmap', coordinateSystem: 'calendar', data }]
    }, 340);
  }

  function donut(rows, opts = {}) {
    const total = sum(rows.map(r => r.value));
    return mount({
      tooltip: { trigger: 'item', formatter: p => `${p.name}<br><b>${p.value}</b>（${p.percent}%）` },
      legend: { orient: 'vertical', right: 8, top: 'middle' },
      series: [{
        type: 'pie', radius: ['46%', '72%'], center: ['38%', '52%'],
        avoidLabelOverlap: true,
        itemStyle: { borderWidth: 2, borderColor: 'transparent' },
        label: { show: false },
        emphasis: { label: { show: true, fontSize: 12, formatter: '{b}\n{d}%' } },
        data: rows.map((r, i) => ({ name: r.name, value: r.value, itemStyle: { color: r.color || palette[i % palette.length] } }))
      }]
    }, opts.height || 240);
  }

  function radar(labels, series, opts = {}) {
    const max = opts.max || 100;
    return mount({
      tooltip: { trigger: 'item' },
      legend: { type: 'scroll', bottom: 0 },
      radar: {
        indicator: labels.map(name => ({ name, max })),
        radius: '62%', center: ['50%', '48%'],
        axisName: { fontSize: 11 },
        splitLine: { lineStyle: { color: 'rgba(120,140,170,.25)' } },
        splitArea: { areaStyle: { color: ['transparent'] } }
      },
      series: [{
        type: 'radar', symbolSize: 4,
        data: series.map((s, i) => ({
          name: s.name, value: s.values,
          lineStyle: { color: palette[i % palette.length], width: 2 },
          itemStyle: { color: palette[i % palette.length] },
          areaStyle: { opacity: 0.12, color: palette[i % palette.length] }
        }))
      }]
    }, opts.height || 320);
  }

  function movingAverage(values, period) {
    return values.map((v, i, a) => {
      const win = a.slice(Math.max(0, i - period + 1), i + 1);
      if (win.includes(null)) return null;
      return +(sum(win) / win.length).toFixed(2);
    });
  }

  function monthKeys(first, last) {
    const out = [];
    const start = new Date(Date.parse(first + 'T00:00:00Z'));
    const end = new Date(Date.parse(last + 'T00:00:00Z'));
    let y = start.getUTCFullYear(), m = start.getUTCMonth();
    for (let guard = 0; guard < 240; guard++) {
      out.push(`${y}-${String(m + 1).padStart(2, '0')}`);
      if (y === end.getUTCFullYear() && m === end.getUTCMonth()) break;
      m += 1;
      if (m > 11) { m = 0; y += 1; }
    }
    return out;
  }

  return { esc, palette, mount, flush, resize, line, bar, stacked, heatmap, calendar, donut, radar, monthKeys };
})();
