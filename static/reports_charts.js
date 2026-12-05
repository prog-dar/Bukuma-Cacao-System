/* Bukuma Cacao sales report charts. Native SVG only: no CDN or JS package. */
(function () {
  'use strict';
  const source = document.getElementById('bukuma-report-data');
  if (!source) return;

  let raw;
  try { raw = JSON.parse(source.textContent); }
  catch (error) { console.error('Unable to read report chart data', error); return; }
  if (!Array.isArray(raw)) return;

  const products = raw.map(function (row) {
    return { name: String(row.name || 'Unnamed product'),
      revenue: Math.max(0, Number(row.revenue) || 0) };
  }).filter(function (row) { return row.revenue > 0; });
  if (!products.length) return;
  products.sort(function (a, b) { return b.revenue - a.revenue; });
  const colors = ['#5379bb','#f0833c','#9d9ea2','#eab334','#569bcf','#74aa54','#405d91','#a65e3c'];
  const money = new Intl.NumberFormat('en-PH', {style:'currency',currency:'PHP',maximumFractionDigits:2});
  const shortMoney = function (n) {
    if (n >= 1000000) return '₱' + (n / 1000000).toFixed(1) + 'm';
    if (n >= 1000) return '₱' + (n / 1000).toFixed(1) + 'k';
    return '₱' + n.toFixed(n % 1 ? 2 : 0);
  };
  const svgNS = 'http://www.w3.org/2000/svg';
  function svg(tag, attrs, value) {
    const node = document.createElementNS(svgNS, tag);
    Object.entries(attrs || {}).forEach(function (entry) { node.setAttribute(entry[0], String(entry[1])); });
    if (value != null) node.textContent = String(value);
    return node;
  }

  // Accessible product mix ring; group the remainder rather than hiding sales.
  const donut = document.getElementById('report-donut');
  const legend = document.getElementById('report-donut-legend');
  if (donut && legend) {
    const total = products.reduce(function (sum, row) { return sum + row.revenue; }, 0);
    const slices = products.slice(0, 7).map(function (row) { return {...row}; });
    if (products.length > 7) {
      slices.push({name: 'Other products', revenue: products.slice(7).reduce(function (sum, row) { return sum + row.revenue; }, 0)});
    }
    const circumference = 2 * Math.PI * 84;
    let offset = 0;
    slices.forEach(function (row, index) {
      const fraction = row.revenue / total;
      const length = circumference * fraction;
      const circle = svg('circle', { cx:120,cy:120,r:84,fill:'none',
        stroke: colors[index], 'stroke-width':36,
        'stroke-dasharray': length + ' ' + (circumference - length),
        'stroke-dashoffset': -offset, transform:'rotate(-90 120 120)' });
      circle.appendChild(svg('title', {}, row.name + ': ' + money.format(row.revenue) + ' (' + (fraction * 100).toFixed(1) + '%)'));
      donut.appendChild(circle);
      offset += length;
      const item = document.createElement('div');
      item.className = 'report-donut-legend-row';
      const swatch = document.createElement('span');
      swatch.className = 'report-legend-swatch'; swatch.style.background = colors[index];
      const label = document.createElement('span');
      label.className = 'report-legend-name'; label.textContent = row.name; label.title = row.name;
      const pct = document.createElement('strong');
      pct.className = 'report-legend-percent'; pct.textContent = (fraction * 100).toFixed(1) + '%';
      item.append(swatch, label, pct);
      legend.appendChild(item);
    });
    const totalNode = document.getElementById('report-donut-total');
    if (totalNode) { totalNode.textContent = money.format(total); totalNode.title = money.format(total); }
  }

  // Responsive SVG revenue-by-product line. Every point links to a real product total.
  const chart = document.getElementById('report-product-line');
  if (chart) {
    const data = products.slice(0, 8);
    const maxVal = Math.max(...data.map(function (p) { return p.revenue; }), 1);
    const x0 = 70, x1 = 726, y0 = 244, y1 = 35;
    const px = function (index) { return data.length === 1 ? (x0 + x1) / 2 : x0 + (x1-x0)*index/(data.length-1); };
    const py = function (revenue) { return y0 - (revenue/maxVal)*(y0-y1); };
    for (let index = 0; index <= 4; index++) {
      const y = y0 - (y0-y1)*index/4;
      chart.appendChild(svg('line', {x1:x0,y1:y,x2:x1,y2:y,stroke:'#e5e3e0','stroke-width':1}));
      chart.appendChild(svg('text', {x:x0-12,y:y+4,'text-anchor':'end'}, shortMoney(maxVal*index/4)));
    }
    const pts = data.map(function (row, i) { return {x:px(i), y:py(row.revenue), row:row}; });
    if (pts.length > 1) {
      const polygon = [[pts[0].x,y0]].concat(pts.map(function (pt) {return [pt.x,pt.y];}),[[pts[pts.length-1].x,y0]])
        .map(function (coord) { return coord.join(','); }).join(' ');
      chart.appendChild(svg('polygon',{points:polygon,fill:'#289b63','fill-opacity':'.08'}));
      chart.appendChild(svg('polyline',{points:pts.map(function (pt) {return pt.x+','+pt.y;}).join(' '),
        fill:'none',stroke:'#23995f','stroke-width':3.5,'stroke-linejoin':'round','stroke-linecap':'round'}));
    }
    pts.forEach(function (pt) {
      const dot = svg('circle',{cx:pt.x,cy:pt.y,r:5.5,fill:'#fff',stroke:'#23995f','stroke-width':3});
      dot.appendChild(svg('title',{},pt.row.name+': '+money.format(pt.row.revenue)));
      chart.appendChild(dot);
    });
    pts.forEach(function (pt) {
      const name = pt.row.name.length > 12 ? pt.row.name.slice(0,11)+'…' : pt.row.name;
      const text = svg('text',{x:pt.x,y:272,'text-anchor':'middle'},name);
      text.appendChild(svg('title',{},pt.row.name));
      chart.appendChild(text);
    });
  }
}());
