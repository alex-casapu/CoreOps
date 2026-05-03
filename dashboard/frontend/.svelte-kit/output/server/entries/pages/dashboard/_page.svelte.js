import { c as create_ssr_component, a as subscribe, o as onDestroy, b as each, e as escape } from "../../../chunks/ssr.js";
import { u as userStore } from "../../../chunks/user.js";
import { w as writable } from "../../../chunks/index.js";
const feedEvents = writable([]);
const wsConnected = writable(false);
let pingTimer = null;
let reconnectTimer = null;
function clearTimers() {
  if (pingTimer) clearInterval(pingTimer);
  if (reconnectTimer) clearTimeout(reconnectTimer);
  pingTimer = null;
  reconnectTimer = null;
}
function disconnectFeed() {
  clearTimers();
  wsConnected.set(false);
}
function eventIcon(ev) {
  switch (ev.type) {
    case "router_decision":
      return "🔀";
    case "think_and_plan":
      return "🧠";
    case "tool_call":
      return "⚡";
    case "tool_result": {
      const code = ev.data.exit_code;
      return code === null || code === 0 ? "✅" : "❌";
    }
    case "agent_response":
      return "💬";
    case "health_check":
      return ev.data.status === "ok" ? "🏥" : ev.data.status === "alert" ? "🚨" : "🏥";
    default:
      return "•";
  }
}
function eventColor(ev) {
  switch (ev.type) {
    case "router_decision":
      return "#6B7280";
    case "think_and_plan":
      return "#7200CF";
    case "tool_call":
      return "#F59E0B";
    case "tool_result": {
      const code = ev.data.exit_code;
      return code === null || code === 0 ? "#00FFBB" : "#EF4444";
    }
    case "agent_response":
      return "#FFFFFF";
    case "health_check":
      return ev.data.status === "ok" ? "#00FFBB" : ev.data.status === "alert" ? "#EF4444" : "#6B7280";
    default:
      return "#6B7280";
  }
}
function eventTitle(ev) {
  const d = ev.data;
  switch (ev.type) {
    case "router_decision":
      return `Router → ${d.agent}`;
    case "think_and_plan":
      return "Pianificazione";
    case "tool_call":
      return String(d.tool ?? "");
    case "tool_result":
      return `${d.tool} — exit ${d.exit_code ?? "—"}`;
    case "agent_response":
      return String(d.agent ?? "Agent");
    case "health_check":
      return `Health — ${d.status}`;
    default:
      return ev.type;
  }
}
function eventBody(ev) {
  const d = ev.data;
  switch (ev.type) {
    case "router_decision":
      return `"${String(d.message_preview ?? "").slice(0, 80)}"`;
    case "think_and_plan":
      return String(d.reasoning ?? "").slice(0, 200);
    case "tool_call":
      return String(d.input ?? "").slice(0, 140);
    case "tool_result":
      return String(d.output_preview ?? "").slice(0, 140);
    case "agent_response":
      return String(d.response_preview ?? "").slice(0, 140);
    case "health_check":
      return String(d.detail ?? "").slice(0, 120);
    default:
      return JSON.stringify(d).slice(0, 120);
  }
}
function timeAgo(iso, _tick) {
  const secs = Math.floor((Date.now() - new Date(iso).getTime()) / 1e3);
  if (secs < 60) return `${secs}s fa`;
  const mins = Math.floor(secs / 60);
  if (mins < 60) return `${mins} min fa`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h fa`;
  return `${Math.floor(hrs / 24)}g fa`;
}
const Page = create_ssr_component(($$result, $$props, $$bindings, slots) => {
  let $$unsubscribe_userStore;
  let $wsConnected, $$unsubscribe_wsConnected;
  let $feedEvents, $$unsubscribe_feedEvents;
  $$unsubscribe_userStore = subscribe(userStore, (value) => value);
  $$unsubscribe_wsConnected = subscribe(wsConnected, (value) => $wsConnected = value);
  $$unsubscribe_feedEvents = subscribe(feedEvents, (value) => $feedEvents = value);
  let metricsInterval;
  let tickInterval;
  onDestroy(() => {
    clearInterval(metricsInterval);
    clearInterval(tickInterval);
    disconnectFeed();
  });
  $$unsubscribe_userStore();
  $$unsubscribe_wsConnected();
  $$unsubscribe_feedEvents();
  return `${$$result.head += `<!-- HEAD_svelte-1q9k33w_START -->${$$result.title = `<title>CoreOps — Overview</title>`, ""}<!-- HEAD_svelte-1q9k33w_END -->`, ""}  <div class="flex items-center justify-between mb-3"><h2 class="text-xs font-medium uppercase tracking-wider text-co-muted" data-svelte-h="svelte-5wurae">Metriche VPS</h2> <div class="flex items-center gap-2">${``} <button class="p-1 rounded text-co-muted hover:text-white transition-colors" title="Aggiorna" data-svelte-h="svelte-frgxte"><svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M23 4v6h-6M1 20v-6h6"></path><path d="M3.51 9a9 9 0 0114.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0020.49 15"></path></svg></button></div></div> <div class="grid grid-cols-2 gap-3 mb-6">${` ${each([0, 1, 2, 3], (_) => {
    return `<div class="card animate-pulse" data-svelte-h="svelte-bmm59p"><div class="h-2.5 w-10 bg-co-border rounded mb-4"></div> <div class="h-7 w-16 bg-co-border rounded mb-1.5"></div> <div class="h-2.5 w-28 bg-co-border rounded mb-4"></div> <div class="h-1.5 w-full bg-co-border rounded-full"></div> </div>`;
  })}`}</div>  <div class="flex items-center justify-between mb-3"><h2 class="text-xs font-medium uppercase tracking-wider text-co-muted" data-svelte-h="svelte-w0c1p">Activity Feed</h2> <span class="flex items-center gap-1.5 text-xs" style="${"color:" + escape($wsConnected ? "#00FFBB" : "#6B7280", true)}"><span class="${"w-1.5 h-1.5 rounded-full " + escape($wsConnected ? "animate-pulse" : "", true)}" style="${"background-color:" + escape($wsConnected ? "#00FFBB" : "#6B7280", true)}"></span> ${escape($wsConnected ? "LIVE" : "offline")}</span></div> <div class="card p-0 overflow-hidden" style="max-height: max(28rem, calc(100vh - 26rem));">${$feedEvents.length === 0 ? `<div class="flex flex-col items-center justify-center py-16 gap-2"><span class="text-2xl opacity-30">${escape($wsConnected ? "📡" : "🔌")}</span> <p class="text-xs text-co-muted">${escape($wsConnected ? "In attesa di eventi..." : "WebSocket non connesso")}</p></div>` : `<div class="overflow-y-auto divide-y divide-co-border" style="max-height: inherit;">${each($feedEvents, (ev) => {
    let icon = eventIcon(ev), color = eventColor(ev), title = eventTitle(ev), body = eventBody(ev);
    return `    <div class="flex items-start gap-3 px-4 py-3 hover:bg-white/[0.025] transition-colors"> <span class="text-base shrink-0 mt-0.5 leading-none">${escape(icon)}</span>  <div class="flex-1 min-w-0"><div class="flex items-baseline justify-between gap-2 mb-0.5"><span class="text-xs font-medium truncate" style="${"color:" + escape(color, true)}">${escape(title)}</span> <span class="text-[10px] text-co-muted shrink-0 tabular-nums">${escape(timeAgo(ev.timestamp))} </span></div> ${body ? `<p class="text-xs text-gray-400 break-all leading-relaxed font-mono">${escape(body)}</p>` : ``}</div> </div>`;
  })}</div>`}</div>`;
});
export {
  Page as default
};
