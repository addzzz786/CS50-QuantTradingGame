(function(){
  const symbolSelect = document.getElementById('symbolSelect');
  const canvas = document.getElementById('chart');
  const ctx = canvas.getContext('2d');
  const chartMsg = document.getElementById('chartMsg');
  const gameInfo = document.getElementById('gameInfo');

  let data = []; // {time:number, value:number}
  let markers = []; // {time:number, price:number, side:'BUY'|'SELL'}
  let view = { xMin: 0, xMax: 1, yMin: 0, yMax: 1 };
  let dragging = false, lastX = 0;

  function setCanvasSize(){
    const parent = canvas.parentElement;
    canvas.width = parent.clientWidth - 2;
  }
  function computeBounds(){
    if(!data.length){ view = {xMin:0,xMax:1,yMin:0,yMax:1}; return; }
    const xs = data.map(p => p.time);
    const ys = data.map(p => p.value);
    let xMin = Math.min(...xs), xMax = Math.max(...xs);
    let yMin = Math.min(...ys), yMax = Math.max(...ys);
    if(markers.length){
      const my = markers.map(m => m.price);
      yMin = Math.min(yMin, ...my);
      yMax = Math.max(yMax, ...my);
    }
    const yPad = (yMax - yMin) * 0.05 || 1;
    view = { xMin, xMax, yMin: yMin - yPad, yMax: yMax + yPad };
  }
  function xToPx(x){ return ( (x - view.xMin) / (view.xMax - view.xMin) ) * canvas.width; }
  function yToPx(y){ return canvas.height - ( (y - view.yMin) / (view.yMax - view.yMin) ) * canvas.height; }

  function drawAxes(){
    ctx.save();
    ctx.strokeStyle = '#334155'; ctx.lineWidth = 1;
    ctx.strokeRect(0,0,canvas.width,canvas.height);
    const steps = 5;
    for(let i=1;i<steps;i++){
      const y = (canvas.height/steps)*i;
      ctx.beginPath(); ctx.moveTo(0,y); ctx.lineTo(canvas.width,y); ctx.stroke();
    }
    ctx.restore();
  }
  function drawSeries(){
    if(!data.length) return;
    ctx.save();
    ctx.strokeStyle = '#60a5fa'; ctx.lineWidth = 1.5;
    ctx.beginPath();
    for(let i=0;i<data.length;i++){
      const p = data[i];
      const x = xToPx(p.time), y = yToPx(p.value);
      if(i===0) ctx.moveTo(x,y); else ctx.lineTo(x,y);
    }
    ctx.stroke();
    ctx.restore();
  }
  function drawMarkers(){
    ctx.save();
    markers.forEach(m => {
      if(m.time < view.xMin || m.time > view.xMax) return;
      const x = xToPx(m.time);
      const y = yToPx(m.price);
      ctx.fillStyle = (m.side === 'BUY') ? '#22c55e' : '#ef4444';
      ctx.beginPath();
      ctx.arc(x, y, 4, 0, Math.PI*2);
      ctx.fill();
      ctx.strokeStyle = '#0b0e13';
      ctx.lineWidth = 1;
      ctx.stroke();
    });
    ctx.restore();
  }
  function draw(){
    ctx.clearRect(0,0,canvas.width,canvas.height);
    drawAxes(); drawSeries(); drawMarkers();
  }
  function fitContent(){ computeBounds(); draw(); }

  async function loadHistory(symbol){
    chartMsg.textContent = 'Loading...';
    try{
      const res = await fetch(`/api/history?symbol=${encodeURIComponent(symbol)}`);
      const j = await res.json();
      data = (j.points || []).map(p => ({ time: p.time, value: p.value }));
      await loadMarkers(symbol, j.visible_until);
      if(!data.length){ chartMsg.textContent = 'No data.'; }
      else { chartMsg.textContent = ''; fitContent(); }
      await refreshGameInfo();
      await refreshPortfolio();
    }catch(e){ chartMsg.textContent = 'Error: ' + e; }
  }

  async function loadMarkers(symbol, visibleUntilISO){
    const vu = new Date(visibleUntilISO).getTime()/1000;
    const all = await fetch('/api/orders').then(r=>r.json());
    markers = all
      .filter(o => o.symbol === symbol && o.time_unix <= vu)
      .map(o => ({ time: o.time_unix, price: o.price, side: o.side }));
  }

  // zoom
  canvas.addEventListener('mousedown', e => { dragging = true; lastX = e.clientX; });
  window.addEventListener('mouseup', () => dragging = false);
  window.addEventListener('mousemove', e => {
    if(!dragging || !data.length) return;
    const dx = e.clientX - lastX; lastX = e.clientX;
    const xRange = (view.xMax - view.xMin);
    const shift = -dx / canvas.width * xRange;
    view.xMin += shift; view.xMax += shift; draw();
  });
  canvas.addEventListener('wheel', e => {
    if(!data.length) return;
    e.preventDefault();
    const mx = e.offsetX / canvas.width;
    const xRange = (view.xMax - view.xMin);
    const delta = Math.sign(e.deltaY) * 0.1 * xRange;
    const xMid = view.xMin + mx * xRange;
    let newMin = view.xMin - delta * mx;
    let newMax = view.xMax + delta * (1 - mx);
    if(newMax - newMin < 60) { const mid = (newMax + newMin)/2; newMin = mid - 30; newMax = mid + 30; }
    view.xMin = newMin; view.xMax = newMax; draw();
  }, { passive:false });

  // UI
  async function refreshGameInfo(){
    const g = await fetch('/api/game').then(r=>r.json());
    gameInfo.textContent = `Month ${g.month_index+1} / ${g.month_count} — Visible until: ${new Date(g.visible_until).toISOString().slice(0,16).replace('T',' ')} | Cash: £${g.cash.toFixed(2)} | Equity: £${g.equity.toFixed(2)} | Total: £${g.total.toFixed(2)}`;
  }
  document.getElementById('play').addEventListener('click', async () => {
    await fetch('/api/play', { method:'POST' });
    await loadHistory(symbolSelect.value);
  });
  document.getElementById('reset').addEventListener('click', async () => {
    await fetch('/api/reset', { method:'POST' });
    await loadHistory(symbolSelect.value);
  });

  // Portfolio & Trading
  async function refreshPortfolio(){
    const o = await fetch('/api/portfolio').then(r=>r.json());
    const tbody = document.querySelector('#portfolio tbody');
    tbody.innerHTML = '';
    (o.positions || []).forEach(r => {
      const pnlClass = (r.unrealized_pnl > 0) ? 'pos' : (r.unrealized_pnl < 0 ? 'neg' : '');
      const tr = document.createElement('tr');
      tr.innerHTML = `<td>${r.symbol}</td>
        <td>${Number(r.qty).toFixed(4)}</td>
        <td>${Number(r.avg_cost).toFixed(4)}</td>
        <td>${Number(r.last).toFixed(4)}</td>
        <td>${Number(r.market_value).toFixed(2)}</td>
        <td class="${pnlClass}">${Number(r.unrealized_pnl).toFixed(2)}</td>`;
      tbody.appendChild(tr);
    });
  }

  const orderForm = document.getElementById('orderForm');
  const orderMsg = document.getElementById('orderMsg');
  orderForm.addEventListener('submit', async e => {
    e.preventDefault();
    const symbol = symbolSelect.value;
    const lastRes = await fetch(`/api/last?symbol=${encodeURIComponent(symbol)}`);
    const lastData = await lastRes.json();
    if(!lastRes.ok){ orderMsg.textContent = `Error: ${lastData.error||'no price available'}`; return; }
    const payload = { symbol, side: document.getElementById('orderSide').value, qty: document.getElementById('orderQty').value };
    orderMsg.textContent = 'Submitting...';
    const res = await fetch('/api/order', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(payload) });
    const data = await res.json();
    orderMsg.textContent = res.ok ? `Filled: ${data.side} ${data.qty} ${data.symbol} @ ${Number(data.price).toFixed(4)} | Cash: £${Number(data.cash).toFixed(2)}` : `Error: ${data.error||'Unknown error'}`;
    await loadHistory(symbolSelect.value); // refresh markers
  });

  window.addEventListener('resize', () => { setCanvasSize(); draw(); });
  document.getElementById('refreshChart').addEventListener('click', () => loadHistory(symbolSelect.value));
  document.getElementById('fitContent').addEventListener('click', fitContent);

  setCanvasSize();
  loadHistory(symbolSelect.value);
})();
