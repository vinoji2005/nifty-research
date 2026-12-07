(() => {
  const canvas = el('tape-canvas');
  const status = el('tape-status');
  const colors = { NIFTY: '#93b7ff', BANKNIFTY: '#d8b4fe', SENSEX: '#f8d590' };
  const toggle = el('tape-all');
  const indexNames = { NIFTY: 'Nifty 50', BANKNIFTY: 'Bank Nifty', SENSEX: 'Sensex' };
  let feed;
  let selected;
  let showAll = false;

  function renderChart() {
    if (canvas.hidden || !feed) return;
    const stocks = feed.stocks.filter(row => row.path.length && (showAll || row.sym === selected));
    const indices = Object.entries(feed.indices);
    const paths = [...stocks.map(row => row.path), ...indices.map(([, row]) => row.path)];
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    if (width < 100 || !height) return;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    const ctx = canvas.getContext('2d');
    ctx.scale(dpr, dpr);
    let min = -0.5, max = 0.5, end = 15;
    for (const path of paths) {
      for (const [minute, move] of path) {
        end = Math.max(end, minute);
        min = Math.min(min, move);
        max = Math.max(max, move);
      }
    }
    const step = Math.max(0.5, Math.ceil((max - min) / 3) / 2);
    min = Math.floor(min / step) * step;
    max = Math.ceil(max / step) * step;
    const x = minute => 54 + minute / end * (width - 76);
    const y = move => 16 + (max - move) / (max - min) * (height - 48);
    ctx.font = '12px system-ui';
    ctx.fillStyle = '#a9bacb';
    for (let value = min; value <= max; value += step) {
      ctx.strokeStyle = value === 0 ? '#8094a9' : '#2a3b4e';
      ctx.beginPath();
      ctx.moveTo(x(0), y(value));
      ctx.lineTo(x(end), y(value));
      ctx.stroke();
      ctx.fillText((value > 0 ? '+' : '') + value + '%', 5, y(value) + 4);
    }
    for (let i = 0; i <= 4; i++) {
      const minute = Math.round(end * i / 4);
      const hhmm = 555 + minute;
      ctx.fillText(String(Math.floor(hhmm / 60)).padStart(2, '0') + ':' + String(hhmm % 60).padStart(2, '0'),
        x(minute) - 15, height - 10);
    }
    function line(path, color, width, opacity, dashed = false) {
      if (!path.length) return;
      ctx.globalAlpha = opacity;
      ctx.lineWidth = width;
      ctx.strokeStyle = color;
      ctx.fillStyle = color;
      ctx.setLineDash(dashed ? [6, 4] : []);
      ctx.beginPath();
      for (const [i, [minute, move]] of path.entries()) {
        if (i === 0 || minute - path[i - 1][0] > 5) ctx.moveTo(x(minute), y(move));
        else ctx.lineTo(x(minute), y(move));
      }
      ctx.stroke();
      const [minute, move] = path.at(-1);
      ctx.beginPath();
      ctx.arc(x(minute), y(move), width, 0, 2 * Math.PI);
      ctx.fill();
    }
    const stockColor = row => row.from_open < 0 ? '#fb7185' : '#61d8ad';
    for (const row of stocks) {
      if (row.sym !== selected) line(row.path, stockColor(row), 0.85, selected ? 0.12 : 0.28);
    }
    for (const [name, row] of indices) line(row.path, colors[name] || '#eeeeee', 2, 1, true);
    const focus = stocks.find(row => row.sym === selected);
    if (focus) line(focus.path, stockColor(focus), 2.5, 1);
  }

  const percentage = value => (value > 0 ? '+' : '') + fmt(value) + '%';
  function renderMovers(id, rows) {
    el(id).replaceChildren(...rows.map(row => {
      const button = document.createElement('button');
      button.className = 'tape-mover';
      button.type = 'button';
      button.title = row.name;
      button.setAttribute('aria-pressed', String(selected === row.sym));
      button.append(row.sym, signed(row.from_open));
      button.lastChild.append('%');
      button.onclick = () => {
        selected = selected === row.sym ? undefined : row.sym;
        render();
        [...el(id).children].find(item => item.firstChild.textContent === row.sym)?.focus();
      };
      return button;
    }));
  }
  function updateView() {
    const hasStocks = feed.stocks.some(row => row.path.length);
    toggle.hidden = !hasStocks;
    toggle.setAttribute('aria-pressed', String(showAll));
    toggle.textContent = showAll ? 'Show indices and selected stock' : 'Show all F&O stock lines';
    const focus = feed.stocks.find(row => row.sym === selected && row.path.length);
    const names = Object.keys(feed.indices).filter(name => feed.indices[name].path.length)
      .map(name => indexNames[name] || name);
    canvas.hidden = !names.length && !focus && !(showAll && hasStocks);
    const shown = showAll ? [...names, 'all available F&O stocks'] : [...names, ...(focus ? [focus.sym] : [])];
    canvas.setAttribute('aria-label', 'Change since market open over time for ' + shown.join(', '));
    renderChart();
  }

  toggle.onclick = () => {
    showAll = !showAll;
    updateView();
  };

  function render() {
    const sorted = [...feed.stocks].sort((a, b) => b.from_open - a.from_open);
    const up = sorted.filter(row => row.from_open > 0);
    const down = sorted.filter(row => row.from_open < 0);
    renderMovers('tape-leaders', up.slice(0, 6));
    renderMovers('tape-laggards', down.slice(-6).reverse());
    const focus = sorted.find(row => row.sym === selected);
    el('tape-focus').textContent = focus
      ? focus.sym + ' · ' + percentage(focus.from_open) + ' since open · ₹' + fmt(focus.ltp)
        + (focus.path.length ? '' : ' · Intraday line unavailable')
      : '';
    el('tape-inspect').hidden = !focus;
    el('tape-sectors').textContent = 'Sector moves from prior close · ' + feed.sectors.map(s => s.name + ' ' + percentage(s.pct)).join(' · ');
    el('tape-indices').replaceChildren(...Object.entries(feed.indices).map(([name, row]) => {
      const card = document.createElement('div');
      card.className = 'orb-side';
      const title = document.createElement('strong');
      title.textContent = indexNames[name] || name;
      title.style.color = colors[name];
      const detail = document.createElement('p');
      const direction = row.from_open > 0 ? 'Up ' + fmt(row.from_open) + '%'
        : row.from_open < 0 ? 'Down ' + fmt(-row.from_open) + '%' : 'Unchanged';
      detail.textContent = direction + ' since open · ' + fmt(row.ltp) + ' points'
        + (feed.market === 'open' && row.delay > 60 ? ' · ' + Math.floor(row.delay / 60) + ' min behind' : '');
      card.append(title, detail);
      return card;
    }));
    const ts = Date.parse(feed.time) / 1000;
    const age = Date.now() / 1000 - ts;
    const timing = feed.market === 'open' ? (age > 90 ? 'Feed delayed' : 'Market open') : feed.market;
    status.textContent = timing + ' · Yahoo Finance and NSE via Market Lab · Feed updated ' + clock(ts) + ' IST';
    const flat = sorted.length - up.length - down.length;
    el('tape-breadth').textContent = 'Since the open, ' + up.length + ' of ' + sorted.length + ' F&O stocks rose, '
      + down.length + ' fell and ' + flat + ' stayed flat.';
    updateView();
  }
  el('tape-inspect').onclick = () => {
    if (!selected) return;
    el('symbol').value = selected;
    lookup(selected);
    el('structureStatus').scrollIntoView({ block: 'center' });
  };
  async function refreshTape() {
    try {
      feed = await api('/api/market-tape');
      render();
    } catch {
      status.textContent = 'Market Lab feed unavailable on port 8810.' + (feed ? ' Showing the last loaded snapshot.' : '');
    } finally {
      setTimeout(refreshTape, 15000);
    }
  }
  addEventListener('resize', renderChart);
  refreshTape();
})();
