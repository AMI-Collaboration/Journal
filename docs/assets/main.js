(function () {
  const el = (tag, cls, html) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (html != null) e.innerHTML = html;
    return e;
  };
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  /* ---------- videos (top of page) ---------- */
  const grid = document.getElementById("video-grid");
  VIDEOS.forEach((v) => {
    grid.appendChild(el("figure", "video",
      `<video autoplay muted loop playsinline controls preload="metadata" poster="${v.poster}"><source src="${v.src}" type="video/mp4"></video>
       <figcaption>${esc(v.caption)}</figcaption>`));
  });

  /* ---------- case studies ---------- */
  function renderCase(c) {
    const art = el("article", "case");
    art.id = "case-" + c.id;

    art.appendChild(el("header", null,
      `<h4 class="case-title">${esc(c.kind)} <span>(${esc(c.kindNote)})</span></h4>
       <p class="task"><strong>Task:</strong> &ldquo;${esc(c.task)}&rdquo;</p>
       <p class="meta">${esc(c.meta)}</p>`));

    // top view + robot team
    const setup = el("div", "setup" + (c.topview ? "" : " no-top"));
    if (c.topview) {
      setup.appendChild(el("figure", "topview",
        `<img src="${c.topview.src}" width="${c.topview.w}" height="${c.topview.h}" loading="lazy" alt="Top view of the initial layout for the ${esc(c.kind)}">
         <figcaption>${esc(c.topview.caption)}</figcaption>`));
    }
    const team = el("div", "team");
    team.innerHTML = `<table class="booktabs teamtab"><thead><tr><th>Robot</th><th>Type</th><th>Mobility</th><th>Start</th></tr></thead><tbody>` +
      c.robots.map((r) => `<tr><td><span class="rid ${r.id}">${r.id}</span></td><td>${esc(r.type)}</td><td>${esc(r.note)}</td><td>${esc(r.room)}<small>${esc(r.where)}</small></td></tr>`).join("") +
      "</tbody></table>";
    setup.appendChild(team);
    art.appendChild(setup);

    // first-person views, two per robot
    art.appendChild(el("p", "sub", "<strong>Robot observations</strong> (two images per robot)"));
    const views = el("div", "views");
    c.robots.forEach((r) => {
      views.appendChild(el("figure", "view",
        `<div class="pair">
           <img src="assets/img/${c.id}/${r.id}_1.jpg" width="640" height="480" loading="lazy" alt="${r.id} (${esc(r.type)}, ${esc(r.room)}) view 1">
           <img src="assets/img/${c.id}/${r.id}_2.jpg" width="640" height="480" loading="lazy" alt="${r.id} (${esc(r.type)}, ${esc(r.room)}) view 2">
         </div>
         <figcaption><span class="rid ${r.id}">${r.id}</span> ${esc(r.type)}, ${esc(r.room)}</figcaption>`));
    });
    art.appendChild(views);

    // joint plan timeline
    art.appendChild(el("p", "sub", "<strong>Joint plan</strong> (columns are time steps, rows are robots)"));
    const scroll = el("div", "table-scroll");
    const t = el("table", "plan");
    let head = "<thead><tr><th></th>";
    for (let i = 0; i < c.steps; i++) head += `<th>t = ${i}</th>`;
    head += "</tr></thead>";
    let body = "<tbody>";
    c.robots.forEach((r) => {
      const row = c.plan[r.id];
      const idle = row.every((s) => !s);
      body += `<tr><th scope="row"><span class="rid ${r.id}">${r.id}</span><small>${esc(r.type)}</small></th>`;
      if (idle) {
        body += `<td colspan="${c.steps}" class="idle-cell">no steps in the joint plan</td>`;
      } else {
        row.forEach((s) => {
          if (!s) { body += '<td class="empty"></td>'; return; }
          body += `<td><div class="step ${s[0]}${s[2] ? " skipped" : ""}"><span class="tag ${s[0]}">${s[0]}</span><p>${esc(s[1])}</p>${s[2] ? `<p class="skipnote">${esc(s[2])}</p>` : ""}</div></td>`;
        });
      }
      body += "</tr>";
    });
    t.innerHTML = head + body + "</tbody>";
    scroll.appendChild(t);
    art.appendChild(scroll);

    art.appendChild(el("p", "story", c.story));

    // scores
    const sc = el("div", "scorebox");
    sc.appendChild(el("h4", "tbl-title", esc(c.scores.title)));
    const st = el("table", "booktabs");
    st.innerHTML = `<thead><tr><th>Method</th>${c.scores.cols.map((x) => `<th>${x} ↑</th>`).join("")}</tr></thead><tbody>` +
      c.scores.rows.map((r) => `<tr class="${/ours/.test(r[0]) ? "ours" : ""}"><td>${esc(r[0])}</td>${r.slice(1).map((v) => `<td>${v}</td>`).join("")}</tr>`).join("") + "</tbody>";
    const wrap = el("div", "table-scroll");
    wrap.appendChild(st);
    sc.appendChild(wrap);
    if (!c.scores.sim) sc.appendChild(el("p", "legend", "TF: Task Fulfillment, GF: Grounded Feasibility, SC: Sequential Consistency, CQ: Collaboration Quality"));
    sc.appendChild(el("p", "note", esc(c.scores.note)));
    art.appendChild(sc);
    return art;
  }
  const cases = document.getElementById("cases");
  CASES.forEach((c) => cases.appendChild(renderCase(c)));

  /* ---------- aggregate tables ---------- */
  const best = AGG.cols.map((_, j) => Math.max(...AGG.rows.map((r) => r[j + 1])));
  document.getElementById("agg").innerHTML =
    `<thead><tr><th>Method</th>${AGG.cols.map((c) => `<th>${c} ↑</th>`).join("")}</tr></thead><tbody>` +
    AGG.rows.map((r) => `<tr class="${/ours/.test(r[0]) ? "ours" : ""}"><td>${r[0]}</td>` +
      r.slice(1).map((v, j) => `<td>${v === best[j] ? `<b>${v.toFixed(2)}</b>` : v.toFixed(2)}</td>`).join("") + "</tr>").join("") + "</tbody>";

  const mean = (k) => SIM.reduce((a, r) => a + r[k], 0) / SIM.length;
  document.getElementById("sim").innerHTML =
    "<thead><tr><th>Task</th><th>Instruction</th><th>Exe ↑</th><th>GCR ↑</th><th>SR ↑</th></tr></thead><tbody>" +
    SIM.map((r) => `<tr><td>${r[0]}</td><td class="instr">${esc(r[1])}</td><td>${r[2].toFixed(2)}</td><td>${r[3].toFixed(2)}</td><td>${r[4].toFixed(2)}</td></tr>`).join("") +
    `<tr class="ours"><td>Mean</td><td></td><td><b>${mean(2).toFixed(2)}</b></td><td><b>${mean(3).toFixed(2)}</b></td><td><b>${mean(4).toFixed(2)}</b></td></tr></tbody>`;
})();
