"""Clean, mobile-friendly HTML dashboard for /admin/metrics."""

from __future__ import annotations

import html
from typing import Any


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""))


def render_metrics_html(metrics: dict[str, Any]) -> str:
    ov = metrics.get("overview") or {}
    events_by_type = metrics.get("events_by_type") or {}
    locations = metrics.get("locations") or []
    top_links = metrics.get("top_shared_links") or []
    all_reports = metrics.get("all_reports") or []
    referrers = metrics.get("referrers") or []
    recent = metrics.get("recent_events") or []

    mobile_pct = (
        int(round((ov.get("mobile_visitors", 0) / ov["unique_visitors"]) * 100))
        if ov.get("unique_visitors")
        else 0
    )
    conv_pct = (
        int(round((ov.get("shared_to_creator_conversions", 0) / ov["shared_viewers_total"]) * 100))
        if ov.get("shared_viewers_total")
        else 0
    )

    loc_rows = "".join(
        f"""<tr>
            <td>{_esc(', '.join(p for p in (r.get('city'), r.get('region'), r.get('country')) if p) or 'Unknown')}</td>
            <td><strong>{_esc(r.get('unique_visitors', 0))}</strong></td>
            <td>{_esc(r.get('events', 0))}</td>
        </tr>"""
        for r in locations
    ) or '<tr><td colspan="3" class="muted">No location data yet</td></tr>'

    link_rows = "".join(
        f"""<tr>
            <td><a href="/w/{_esc(r.get('share_id'))}" target="_blank">/w/{_esc(r.get('share_id'))}</a></td>
            <td><strong>{_esc(r.get('views', 0))}</strong></td>
            <td>{_esc(r.get('unique_viewers', 0))}</td>
            <td>{_esc(r.get('shares', 0))}</td>
        </tr>"""
        for r in top_links
    ) or '<tr><td colspan="4" class="muted">No shared links viewed yet</td></tr>'

    all_rep_rows = "".join(
        f"""<tr>
            <td><a href="/w/{_esc(r.get('share_id'))}" target="_blank">/w/{_esc(r.get('share_id'))}</a></td>
            <td><span class="tag">{'DEMO' if r.get('is_demo') else 'LIVE'}</span></td>
            <td>{_esc(r.get('athlete_name'))}</td>
            <td>{_esc(r.get('archetype') or '—')}</td>
            <td>{_esc(r.get('activities', 0))}</td>
            <td><strong>{_esc(r.get('views', 0))}</strong></td>
            <td>{_esc(r.get('shares', 0))}</td>
            <td class="mono">{_esc(str(r.get('created_at', ''))[:19].replace('T', ' '))}</td>
        </tr>"""
        for r in all_reports
    ) or '<tr><td colspan="8" class="muted">No Wrapped links created yet</td></tr>'

    ref_rows = "".join(
        f"""<tr>
            <td>{_esc(r.get('referrer_host'))}</td>
            <td><strong>{_esc(r.get('unique_visitors', 0))}</strong></td>
            <td>{_esc(r.get('hits', 0))}</td>
        </tr>"""
        for r in referrers
    ) or '<tr><td colspan="3" class="muted">Direct / no referrers yet</td></tr>'

    ev_badges = "".join(
        f'<div class="ev-chip"><span>{_esc(k)}</span><strong>{_esc(v)}</strong></div>'
        for k, v in events_by_type.items()
    ) or '<span class="muted">No events recorded yet</span>'

    recent_rows = "".join(
        f"""<tr>
            <td class="mono">{_esc(str(r.get('created_at', ''))[:19].replace('T', ' '))}</td>
            <td><span class="tag">{_esc(r.get('event_type'))}</span></td>
            <td>{_esc(', '.join(p for p in (r.get('city'), r.get('country')) if p) or '—')}</td>
            <td>{'📱' if r.get('is_mobile') else '💻'}</td>
            <td>{f'<a href="/w/{_esc(r["share_id"])}">/w/{_esc(r["share_id"])}</a>' if r.get('share_id') else '—'}</td>
        </tr>"""
        for r in recent
    ) or '<tr><td colspan="5" class="muted">No recent activity</td></tr>'

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Garmin Wrapped — Metrics</title>
  <style>
    :root {{
      --blue: #007cc3;
      --ink: #0c1b2a;
      --soft: #4c6278;
      --bg: #f3f9ff;
      --card: #ffffff;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: var(--bg);
      color: var(--ink);
      padding: 20px clamp(14px, 4vw, 40px) 48px;
    }}
    .wrap {{ max-width: 1080px; margin: 0 auto; }}
    header {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 12px;
      margin-bottom: 20px;
    }}
    h1 {{ margin: 0; font-size: 1.55rem; }}
    .sub {{ color: var(--soft); font-size: 0.88rem; }}
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(165px, 1fr));
      gap: 12px;
      margin-bottom: 20px;
    }}
    .kpi {{
      background: var(--card);
      border: 1px solid #d7e9f7;
      border-radius: 16px;
      padding: 16px;
      box-shadow: 0 8px 20px rgba(0, 76, 122, 0.06);
    }}
    .kpi strong {{ display: block; font-size: 1.85rem; color: var(--blue); line-height: 1.1; }}
    .kpi span {{ display: block; font-size: 0.82rem; font-weight: 700; margin-top: 4px; }}
    .kpi small {{ display: block; font-size: 0.74rem; color: var(--soft); margin-top: 2px; }}
    .grid-2 {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
      gap: 16px;
      margin-bottom: 16px;
    }}
    .panel {{
      background: var(--card);
      border: 1px solid #d7e9f7;
      border-radius: 18px;
      padding: 16px 18px;
      margin-bottom: 16px;
      overflow-x: auto;
    }}
    .panel h2 {{ margin: 0 0 12px; font-size: 1.05rem; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.86rem; }}
    th, td {{ text-align: left; padding: 8px 6px; border-bottom: 1px solid #edf4fa; }}
    th {{ font-size: 0.75rem; text-transform: uppercase; letter-spacing: 0.05em; color: var(--soft); }}
    a {{ color: var(--blue); text-decoration: none; font-weight: 600; }}
    a:hover {{ text-decoration: underline; }}
    .muted {{ color: var(--soft); text-align: center; padding: 14px; }}
    .ev-row {{ display: flex; flex-wrap: wrap; gap: 8px; }}
    .ev-chip {{
      display: inline-flex;
      align-items: center;
      gap: 8px;
      background: #eef7fe;
      border-radius: 999px;
      padding: 6px 12px;
      font-size: 0.82rem;
    }}
    .tag {{
      display: inline-block;
      background: #e6f4fd;
      color: #005487;
      border-radius: 8px;
      padding: 2px 8px;
      font-size: 0.76rem;
      font-weight: 700;
    }}
    .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.78rem; color: var(--soft); }}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <div>
        <h1>▲ Garmin Wrapped Metrics</h1>
        <div class="sub">Privacy-friendly, IP-free analytics from SQLite</div>
      </div>
      <a href="/">← Back to App</a>
    </header>

    <section class="kpi-grid">
      <div class="kpi">
        <strong>{_esc(ov.get('unique_visitors', 0))}</strong>
        <span>Unique Visitors</span>
        <small>{mobile_pct}% mobile</small>
      </div>
      <div class="kpi">
        <strong>{_esc(ov.get('unique_garmin_accounts', 0))}</strong>
        <span>Garmin Users</span>
        <small>{_esc(ov.get('live_reports', 0))} live / {_esc(ov.get('demo_reports', 0))} demo</small>
      </div>
      <div class="kpi">
        <strong>{_esc(ov.get('total_shares', 0))}</strong>
        <span>Total Shares</span>
        <small>{_esc(ov.get('share_link_count', 0))} links • {_esc(ov.get('share_png_count', 0))} PNGs</small>
      </div>
      <div class="kpi">
        <strong>{_esc(ov.get('shared_only_viewers', 0))}</strong>
        <span>Shared-Only Viewers</span>
        <small>Viewed /w/ link, didn't sync</small>
      </div>
      <div class="kpi">
        <strong>{_esc(ov.get('shared_to_creator_conversions', 0))}</strong>
        <span>Shared → Creator</span>
        <small>{conv_pct}% of shared viewers</small>
      </div>
    </section>

    <section class="panel">
      <h2>Events Breakdown</h2>
      <div class="ev-row">{ev_badges}</div>
    </section>

    <div class="grid-2">
      <section class="panel">
        <h2>🌍 Visitor Locations</h2>
        <table>
          <thead><tr><th>Location</th><th>Visitors</th><th>Events</th></tr></thead>
          <tbody>{loc_rows}</tbody>
        </table>
      </section>

      <section class="panel">
        <h2>🔗 Top Referrers</h2>
        <table>
          <thead><tr><th>Source</th><th>Visitors</th><th>Hits</th></tr></thead>
          <tbody>{ref_rows}</tbody>
        </table>
      </section>
    </div>

    <section class="panel">
      <h2>🗂️ All Created Wrappeds ({len(all_reports)})</h2>
      <table>
        <thead><tr><th>Link</th><th>Type</th><th>Athlete</th><th>Archetype</th><th>Activities</th><th>Views</th><th>Shares</th><th>Created (UTC)</th></tr></thead>
        <tbody>{all_rep_rows}</tbody>
      </table>
    </section>

    <section class="panel">
      <h2>📤 Most Viewed Shared Wrappeds</h2>
      <table>
        <thead><tr><th>Link</th><th>Views</th><th>Unique Viewers</th><th>Shares</th></tr></thead>
        <tbody>{link_rows}</tbody>
      </table>
    </section>

    <section class="panel">
      <h2>🕒 Recent Activity (Last 25)</h2>
      <table>
        <thead><tr><th>UTC Time</th><th>Event</th><th>Location</th><th>Dev</th><th>Wrapped</th></tr></thead>
        <tbody>{recent_rows}</tbody>
      </table>
    </section>
  </div>
</body>
</html>
"""
