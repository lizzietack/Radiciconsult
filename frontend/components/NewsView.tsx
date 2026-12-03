"use client";
import { useState } from "react";
import type { News } from "@/lib/types";
import { fmtTime } from "@/lib/time";
import { useApi } from "@/lib/useApi";

const TOPICS = ["all", "gold", "fed", "inflation", "labour", "dollar", "yields", "geopolitics", "central_banks"];

export function NewsView() {
  const [topic, setTopic] = useState("all");
  const news = useApi<News[]>(`news?limit=100${topic === "all" ? "" : `&topic=${topic}`}`, 60_000);
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-lg font-semibold">News Intelligence</h1>
        <p className="text-sm text-slate-400">
          Finnhub market news, de-duplicated, each with its source link and publication time. Topic tags come from a keyword
          heuristic and are not an impact assessment.
        </p>
      </div>
      <div className="flex flex-wrap gap-1">
        {TOPICS.map((t) => (
          <button key={t} onClick={() => setTopic(t)} aria-pressed={topic === t}
            className={`rounded px-2 py-0.5 text-xs ${topic === t ? "bg-gold-500 text-ink-950" : "bg-ink-800 text-slate-300"}`}>{t}</button>
        ))}
      </div>
      {news.data && news.data.length ? (
        <ul data-testid="news-list" className="divide-y divide-ink-800 rounded-md border border-ink-700 bg-ink-900">
          {news.data.map((n) => (
            <li key={n.id} className="p-3">
              <a href={n.url} target="_blank" rel="noopener noreferrer nofollow" className="font-medium text-slate-100 hover:text-gold-400">{n.title}</a>
              <div className="mt-0.5 flex flex-wrap gap-x-3 text-xs text-slate-500">
                <span>{n.source}</span><span>published {fmtTime(n.published_at)}</span><span>via {n.provider}</span>
                {n.topics.map((t) => <span key={t} className="text-gold-400">#{t}</span>)}
              </div>
              {n.summary && <p className="mt-1 line-clamp-2 text-sm text-slate-400">{n.summary}</p>}
            </li>
          ))}
        </ul>
      ) : <p className="text-slate-500">{news.loading ? "Loading…" : "No news stored. Configure FINNHUB_API_KEY in .env."}</p>}
    </div>
  );
}
