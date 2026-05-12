from __future__ import annotations

import pandas as pd
from datetime import datetime, timezone

from config import COLLECTION_ID


def generate_html_report(df: pd.DataFrame, df_groups: pd.DataFrame, collection_owner: str | None, output_path: str) -> None:
    high = len(df[df["sybil_risk"].str.startswith("🔴")])
    medium = len(df[df["sybil_risk"].str.startswith("🟡")])
    low_risk = len(df[df["sybil_risk"].str.startswith("🟠")])
    clean = len(df[df["sybil_risk"].str.startswith("🟢")])
    clusters = len(df_groups)

    rows_html = ""
    for _, r in df.iterrows():
        risk = r["sybil_risk"]
        if "OWNER" in risk:
            cls = "risk-owner"
        elif "HIGH" in risk:
            cls = "risk-high"
        elif "MEDIUM" in risk:
            cls = "risk-medium"
        elif "LOW" in risk:
            cls = "risk-low"
        else:
            cls = "risk-clean"

        addr = r["address"]
        short = addr[:8] + "…" + addr[-6:]
        funder = r["funder_address"]
        funder_short = (funder[:8] + "…" + funder[-6:]) if funder not in ("—", "high-volume, skipped") else funder
        funder_link = (
            f'<a href="https://matrix.subscan.io/account/{funder}" target="_blank">{funder_short}</a>'
            if funder not in ("—", "high-volume, skipped") else funder_short
        )
        collector = r.get("collector_address", "—")
        collector_cell = (
            f'<a href="https://matrix.subscan.io/account/{collector}" target="_blank">'
            f'{collector[:8]}…{collector[-6:]}</a>'
            if collector != "—" else "—"
        )

        rows_html += f"""
        <tr class="{cls}" data-addr="{addr}" data-funder="{funder}">
          <td><a href="{r['subscan_link']}" target="_blank">{short}</a></td>
          <td class="text-center">{r['token_count']}</td>
          <td>{funder_link}</td>
          <td class="text-center">{r.get('funder_class', '—')}</td>
          <td class="text-center">{r['wallets_sharing_funder']}</td>
          <td>{r['funded_at']}</td>
          <td class="text-center">{r['outgoing_tx_count']}</td>
          <td class="text-center">{r['total_nft_count'] if r['total_nft_count'] is not None else '—'}</td>
          <td class="text-center">{collector_cell}</td>
          <td class="text-center"><span class="badge {cls}">{risk}</span></td>
          <td class="text-center"><strong>{r['risk_score']}</strong></td>
          <td class="reasons">{r['risk_reasons']}</td>
        </tr>"""

    groups_html = ""
    if not df_groups.empty:
        for _, g in df_groups.iterrows():
            fa = g["funder_address"]
            wallets = g["wallet_list"].split(", ")
            wallet_links = " ".join([
                f'<a href="https://matrix.subscan.io/account/{w}" target="_blank">{w[:8]}…</a>'
                for w in wallets
            ])
            fc = g.get("funder_class", "OPERATOR")
            fc_badge = {"OPERATOR": "risk-high", "DISTRIBUTOR": "risk-medium", "EXCHANGE": "risk-clean"}.get(fc, "risk-high")
            groups_html += f"""
            <div class="cluster-card">
              <div class="cluster-header">
                <strong>Funder:</strong>
                <a href="{g['funder_subscan']}" target="_blank">{fa}</a>
                <span class="badge {fc_badge}">{fc}</span>
                <span class="badge risk-high">Controls {g['controlled_wallets']} wallets</span>
              </div>
              <div class="cluster-wallets">{wallet_links}</div>
            </div>"""
    else:
        groups_html = '<p class="muted">No shared-funder clusters detected.</p>'

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Sybil Report — Enjin Collection {COLLECTION_ID}</title>
<style>
  :root {{
    --bg: #0f1117; --surface: #161b22; --surface2: #1c2028;
    --border: #30363d; --text: #e6edf3; --muted: #8b949e; --faint: #484f58;
    --primary: #4f98a3; --high: #f85149; --medium: #d29922; --low: #e3b341; --clean: #3fb950; --owner: #a78bfa;
    --radius: 8px; --font: 'Inter', 'Segoe UI', system-ui, sans-serif;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ background: var(--bg); color: var(--text); font-family: var(--font); font-size: 14px; line-height: 1.5; }}
  a {{ color: var(--primary); text-decoration: none; }} a:hover {{ text-decoration: underline; }}
  .header {{ background: var(--surface); border-bottom: 1px solid var(--border); padding: 24px 32px; display: flex; align-items: center; gap: 16px; }}
  .logo {{ width: 36px; height: 36px; }}
  .header h1 {{ font-size: 20px; font-weight: 600; }}
  .header p {{ color: var(--muted); font-size: 13px; margin-top: 2px; }}
  .container {{ max-width: 1400px; margin: 0 auto; padding: 24px 32px; }}
  .kpis {{ display: grid; grid-template-columns: repeat(5, 1fr); gap: 12px; margin-bottom: 28px; }}
  .kpi {{ background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 16px 20px; }}
  .kpi-value {{ font-size: 28px; font-weight: 700; }}
  .kpi-label {{ color: var(--muted); font-size: 12px; text-transform: uppercase; letter-spacing: 0.05em; margin-top: 4px; }}
  .kpi.kpi-high .kpi-value {{ color: var(--high); }}
  .kpi.kpi-medium .kpi-value {{ color: var(--medium); }}
  .kpi.kpi-clean .kpi-value {{ color: var(--clean); }}
  h2 {{ font-size: 16px; font-weight: 600; margin-bottom: 14px; padding-bottom: 8px; border-bottom: 1px solid var(--border); }}
  .section {{ margin-bottom: 36px; }}
  .table-wrap {{ overflow-x: auto; border: 1px solid var(--border); border-radius: var(--radius); }}
  table {{ width: 100%; border-collapse: collapse; }}
  th {{ background: var(--surface2); color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; padding: 10px 14px; text-align: left; white-space: nowrap; border-bottom: 1px solid var(--border); position: sticky; top: 0; }}
  td {{ padding: 9px 14px; border-bottom: 1px solid var(--border); vertical-align: middle; white-space: nowrap; }}
  tr:last-child td {{ border-bottom: none; }}
  tr.risk-high {{ background: rgba(248,81,73,0.05); }}
  tr.risk-medium {{ background: rgba(210,153,34,0.05); }}
  .text-center {{ text-align: center; }}
  .badge {{ display: inline-block; padding: 2px 8px; border-radius: 12px; font-size: 12px; font-weight: 500; }}
  .badge.risk-high {{ background: rgba(248,81,73,0.15); color: var(--high); }}
  .badge.risk-medium {{ background: rgba(210,153,34,0.15); color: var(--medium); }}
  .badge.risk-low {{ background: rgba(227,179,65,0.12); color: var(--low); }}
  .badge.risk-clean {{ background: rgba(63,185,80,0.12); color: var(--clean); }}
  .badge.risk-owner {{ background: rgba(167,139,250,0.15); color: var(--owner); }}
  tr.risk-owner {{ background: rgba(167,139,250,0.06); }}
  .reasons {{ color: var(--muted); font-size: 12px; white-space: normal; min-width: 180px; }}
  .muted {{ color: var(--muted); }}
  .search-bar {{ margin-bottom: 16px; }}
  .search-bar input {{
    background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
    color: var(--text); padding: 8px 14px; width: 360px; font-size: 13px;
  }}
  .search-bar input:focus {{ outline: 2px solid var(--primary); border-color: transparent; }}
  .cluster-card {{ background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px 18px; margin-bottom: 10px; }}
  .cluster-header {{ display: flex; align-items: center; gap: 10px; margin-bottom: 8px; flex-wrap: wrap; }}
  .cluster-wallets {{ display: flex; flex-wrap: wrap; gap: 8px; margin-top: 6px; }}
  .cluster-wallets a {{ background: var(--surface2); border: 1px solid var(--border); border-radius: 4px; padding: 3px 8px; font-size: 12px; font-family: monospace; }}
  .footer {{ color: var(--faint); font-size: 12px; padding: 24px 32px; border-top: 1px solid var(--border); text-align: center; }}
  @media (max-width: 768px) {{ .kpis {{ grid-template-columns: repeat(2, 1fr); }} .container {{ padding: 16px; }} }}
</style>
</head>
<body>
<header class="header">
  <svg class="logo" viewBox="0 0 36 36" fill="none">
    <rect width="36" height="36" rx="8" fill="#4f98a3" opacity="0.15"/>
    <path d="M18 6L30 12V24L18 30L6 24V12L18 6Z" stroke="#4f98a3" stroke-width="2" fill="none"/>
    <path d="M18 6V30M6 12L30 24M30 12L6 24" stroke="#4f98a3" stroke-width="1" opacity="0.5"/>
  </svg>
  <div>
    <h1>Sybil Detector — Collection {COLLECTION_ID}</h1>
    <p>Enjin Matrixchain &nbsp;·&nbsp; Generated {datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")} &nbsp;·&nbsp; <a href="https://matrix.subscan.io/multitoken_collection/{COLLECTION_ID}" target="_blank">View on Subscan ↗</a></p>
  </div>
</header>
<div class="container">
  <div class="kpis">
    <div class="kpi kpi-high"><div class="kpi-value">{high}</div><div class="kpi-label">🔴 High Risk</div></div>
    <div class="kpi kpi-medium"><div class="kpi-value">{medium}</div><div class="kpi-label">🟡 Medium Risk</div></div>
    <div class="kpi"><div class="kpi-value">{low_risk}</div><div class="kpi-label">🟠 Low Risk</div></div>
    <div class="kpi kpi-clean"><div class="kpi-value">{clean}</div><div class="kpi-label">🟢 Clean</div></div>
    <div class="kpi"><div class="kpi-value">{clusters}</div><div class="kpi-label">⛓ Shared Funder Clusters</div></div>
  </div>
  <div class="section">
    <h2>⛓ Sybil Clusters (Shared Funder Wallets)</h2>
    {groups_html}
  </div>
  <div class="section">
    <h2>📋 All Holders — Risk Ranking</h2>
    <div class="search-bar">
      <input type="text" id="searchInput" placeholder="Filter by address, funder, or risk level…" oninput="filterTable()">
    </div>
    <div class="table-wrap">
      <table id="holdersTable">
        <thead>
          <tr>
            <th>Wallet Address</th>
            <th class="text-center">Tokens Held</th>
            <th>Funder Wallet</th>
            <th class="text-center">Funder Type</th>
            <th class="text-center">Wallets Sharing Funder</th>
            <th>Funded At</th>
            <th class="text-center">Outgoing TXs</th>
            <th class="text-center">Total MultiTokens</th>
            <th class="text-center">Collector Wallet</th>
            <th>Risk Level</th>
            <th class="text-center">Score</th>
            <th>Reasons</th>
          </tr>
        </thead>
        <tbody>{rows_html}</tbody>
      </table>
    </div>
  </div>
</div>
<footer class="footer">
  Sybil analysis based on funding graph topology. Signals: shared OPERATOR funder, burst funding window, collector cluster, new wallet at claim time, low activity, single-collection holdings. Always manually verify before taking action.
</footer>
<script>
function filterTable() {{
  const q = document.getElementById('searchInput').value.toLowerCase();
  document.querySelectorAll('#holdersTable tbody tr').forEach(row => {{
    const text = row.textContent.toLowerCase();
    const addr = (row.dataset.addr || '').toLowerCase();
    const funder = (row.dataset.funder || '').toLowerCase();
    row.style.display = (text.includes(q) || addr.includes(q) || funder.includes(q)) ? '' : 'none';
  }});
}}
</script>
</body>
</html>"""

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html)


def generate_network_map(
    df: pd.DataFrame,
    df_groups: pd.DataFrame,
    collector_to_wallets: dict[str, list[str]],
    collection_owner: str | None,
    output_path: str,
) -> None:
    """Generates a self-contained D3.js force-directed network map HTML file."""
    import json as _json

    nodes = []
    edges = []
    seen_nodes: set[str] = set()

    def add_node(node_id: str, node_type: str, **attrs):
        if node_id not in seen_nodes:
            seen_nodes.add(node_id)
            nodes.append({"id": node_id, "type": node_type, **attrs})

    # Add holder nodes
    for _, r in df.iterrows():
        risk_label = r["sybil_risk"]
        addr = r["address"]
        if "OWNER" in risk_label or addr == collection_owner:
            level = "OWNER"
            node_type = "owner"
        elif "HIGH" in risk_label:
            level = "HIGH"
            node_type = "holder"
        elif "MEDIUM" in risk_label:
            level = "MEDIUM"
            node_type = "holder"
        elif "LOW" in risk_label:
            level = "LOW"
            node_type = "holder"
        else:
            level = "CLEAN"
            node_type = "holder"
        add_node(
            addr,
            node_type,
            risk_score=int(r["risk_score"]),
            risk_label=level,
            reasons=str(r.get("risk_reasons", "")),
            short=addr[:8] + "…" + addr[-6:],
            full=addr,
            subscan=f"https://matrix.subscan.io/account/{addr}",
        )

    # Add funder hub nodes and edges
    if not df_groups.empty:
        for _, g in df_groups.iterrows():
            fc = g.get("funder_class", "OPERATOR")
            if fc == "OPERATOR":
                funder_addr = g["funder_address"]
                add_node(funder_addr, "funder", risk_score=0, risk_label="FUNDER",
                         reasons="", short=funder_addr[:8] + "…" + funder_addr[-6:],
                         full=funder_addr, subscan=f"https://matrix.subscan.io/account/{funder_addr}")
                for wallet in g["wallet_list"].split(", "):
                    if wallet in seen_nodes:
                        edges.append({"source": funder_addr, "target": wallet, "type": "funder"})

    # Add collector nodes and edges
    for collector, wallets in collector_to_wallets.items():
        add_node(collector, "collector", risk_score=0, risk_label="COLLECTOR",
                 reasons="NFT collector wallet", short=collector[:8] + "…" + collector[-6:],
                 full=collector, subscan=f"https://matrix.subscan.io/account/{collector}")
        for wallet in wallets:
            if wallet in seen_nodes:
                edges.append({"source": wallet, "target": collector, "type": "collector"})

    graph_json = _json.dumps({"nodes": nodes, "edges": edges})

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>Sybil Network Map — Collection {COLLECTION_ID}</title>
<script src="https://d3js.org/d3.v7.min.js"></script>
<style>
  body {{ margin: 0; background: #0f1117; color: #e6edf3; font-family: 'Inter', system-ui, sans-serif; overflow: hidden; }}
  #controls {{ position: fixed; top: 16px; left: 16px; z-index: 10; background: #161b22; border: 1px solid #30363d; border-radius: 8px; padding: 12px 16px; font-size: 13px; }}
  #controls h3 {{ margin: 0 0 8px; font-size: 14px; }}
  #controls label {{ display: flex; align-items: center; gap: 6px; margin: 4px 0; cursor: pointer; }}
  #tooltip {{ position: fixed; background: #161b22; border: 1px solid #30363d; border-radius: 6px; padding: 10px 14px; font-size: 12px; pointer-events: none; opacity: 0; max-width: 320px; transition: opacity 0.15s; z-index: 20; }}
  #tooltip strong {{ display: block; margin-bottom: 4px; font-size: 13px; word-break: break-all; }}
  .legend {{ margin-top: 12px; border-top: 1px solid #30363d; padding-top: 8px; }}
  .legend-item {{ display: flex; align-items: center; gap: 6px; margin: 3px 0; }}
  .legend-dot {{ width: 10px; height: 10px; border-radius: 50%; flex-shrink: 0; }}
</style>
</head>
<body>
<div id="controls">
  <h3>Network Map — Collection {COLLECTION_ID}</h3>
  <div>Filter by risk:</div>
  <label><input type="checkbox" checked data-level="HIGH"> 🔴 High</label>
  <label><input type="checkbox" checked data-level="MEDIUM"> 🟡 Medium</label>
  <label><input type="checkbox" checked data-level="LOW"> 🟠 Low</label>
  <label><input type="checkbox" checked data-level="CLEAN"> 🟢 Clean</label>
  <div class="legend">
    <div class="legend-item"><div class="legend-dot" style="background:#a78bfa"></div> Collection owner</div>
    <div class="legend-item"><div class="legend-dot" style="background:#4f98a3"></div> Funder hub (OPERATOR)</div>
    <div class="legend-item"><div class="legend-dot" style="background:#e06c1a"></div> Collector wallet</div>
    <div class="legend-item"><div class="legend-dot" style="background:#f85149"></div> High risk holder</div>
    <div class="legend-item"><div class="legend-dot" style="background:#d29922"></div> Medium risk holder</div>
    <div class="legend-item"><div class="legend-dot" style="background:#e3b341"></div> Low risk holder</div>
    <div class="legend-item"><div class="legend-dot" style="background:#3fb950"></div> Clean holder</div>
  </div>
  <div style="margin-top:10px;font-size:11px;color:#8b949e">Click node to open Subscan<br>Click address in tooltip to copy</div>
</div>
<div id="tooltip"></div>
<svg id="graph"></svg>
<script>
const data = {graph_json};

const colorMap = {{
  HIGH: "#f85149", MEDIUM: "#d29922", LOW: "#e3b341", CLEAN: "#3fb950",
  FUNDER: "#4f98a3", COLLECTOR: "#e06c1a", OWNER: "#a78bfa"
}};

const sizeMap = node => {{
  if (node.type === "owner") return 26;
  if (node.type === "funder" || node.type === "collector") return 22;
  return Math.max(7, Math.min(24, node.risk_score * 0.24));
}};

const width = window.innerWidth, height = window.innerHeight;
const svg = d3.select("#graph").attr("width", width).attr("height", height);
const g = svg.append("g");

svg.call(d3.zoom().scaleExtent([0.1, 8]).on("zoom", e => g.attr("transform", e.transform)));

const sim = d3.forceSimulation(data.nodes)
  .force("link", d3.forceLink(data.edges).id(d => d.id).distance(90).strength(0.6))
  .force("charge", d3.forceManyBody().strength(-300))
  .force("center", d3.forceCenter(width / 2, height / 2))
  .force("collide", d3.forceCollide().radius(d => sizeMap(d) + 4));

const link = g.append("g").selectAll("line")
  .data(data.edges).join("line")
  .attr("stroke", d => d.type === "funder" ? "#4f98a3" : "#e06c1a")
  .attr("stroke-width", d => d.type === "collector" ? 2 : 1)
  .attr("stroke-opacity", 0.45);

const node = g.append("g").selectAll("circle")
  .data(data.nodes).join("circle")
  .attr("r", sizeMap)
  .attr("fill", d => colorMap[d.risk_label] || "#888")
  .attr("stroke", d => d.type === "owner" ? "#c4b5fd" : "#0f1117")
  .attr("stroke-width", d => d.type === "owner" ? 2.5 : 1.5)
  .style("cursor", "pointer")
  .on("click", (e, d) => {{ if (d.subscan) window.open(d.subscan, "_blank"); }})
  .call(d3.drag()
    .on("start", (e, d) => {{ if (!e.active) sim.alphaTarget(0.3).restart(); d.fx = d.x; d.fy = d.y; }})
    .on("drag", (e, d) => {{ d.fx = e.x; d.fy = e.y; }})
    .on("end", (e, d) => {{ if (!e.active) sim.alphaTarget(0); d.fx = null; d.fy = null; }}));

const tooltip = d3.select("#tooltip");
node
  .on("mouseover", (e, d) => {{
    const addrHtml = `<span class="copy-addr" title="Click to copy" onclick="navigator.clipboard.writeText('${{d.full || d.id}}');this.textContent='Copied!';setTimeout(()=>this.textContent='${{d.full || d.id}}',1500)" style="cursor:pointer;font-family:monospace;word-break:break-all;display:block;margin:4px 0;padding:3px 6px;background:#1c2028;border-radius:4px;font-size:11px">${{d.full || d.id}}</span>`;
    const subscanHtml = d.subscan ? `<a href="${{d.subscan}}" target="_blank" style="color:#4f98a3;font-size:11px">Open on Subscan ↗</a>` : "";
    tooltip.style("opacity", 1)
      .html(`<strong>${{d.type === "owner" ? "👑 Collection Owner" : d.type === "funder" ? "⛓ Funder Hub" : d.type === "collector" ? "📥 Collector" : "Risk: " + d.risk_label + " (" + d.risk_score + ")"}}</strong>${{addrHtml}}${{d.reasons ? "<br><span style='color:#8b949e'>" + d.reasons + "</span>" : ""}}${{subscanHtml}}`)
      .style("left", (e.clientX + 14) + "px")
      .style("top", (e.clientY - 10) + "px");
    link.attr("stroke-opacity", l =>
      l.source.id === d.id || l.target.id === d.id ? 0.9 : 0.1);
  }})
  .on("mousemove", e => tooltip.style("left", (e.clientX + 14) + "px").style("top", (e.clientY - 10) + "px"))
  .on("mouseout", () => {{ tooltip.style("opacity", 0); link.attr("stroke-opacity", 0.45); }});

sim.on("tick", () => {{
  link.attr("x1", d => d.source.x).attr("y1", d => d.source.y)
      .attr("x2", d => d.target.x).attr("y2", d => d.target.y);
  node.attr("cx", d => d.x).attr("cy", d => d.y);
}});

// Filter checkboxes
document.querySelectorAll("#controls input[type=checkbox]").forEach(cb => {{
  cb.addEventListener("change", () => {{
    const hidden = new Set([...document.querySelectorAll("#controls input:not(:checked)")]
      .map(c => c.dataset.level));
    node.style("display", d => {{
      if (d.type !== "holder") return null;
      return hidden.has(d.risk_label) ? "none" : null;
    }});
    link.style("display", l => {{
      const sHidden = l.source.type === "holder" && hidden.has(l.source.risk_label);
      const tHidden = l.target.type === "holder" && hidden.has(l.target.risk_label);
      return (sHidden || tHidden) ? "none" : null;
    }});
  }});
}});
</script>
</body>
</html>"""

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html)
