import { c as create_ssr_component, d as add_attribute } from "../../../../chunks/ssr.js";
import "../../../../chunks/user.js";
const Page = create_ssr_component(($$result, $$props, $$bindings, slots) => {
  return `${$$result.head += `<!-- HEAD_svelte-1r2b6v_START -->${$$result.title = `<title>CoreOps — Agenti</title>`, ""}<!-- HEAD_svelte-1r2b6v_END -->`, ""} <div class="space-y-4"> <div class="card"><div class="flex items-center justify-between"><div data-svelte-h="svelte-wh98pq"><h2 class="text-sm font-medium mb-0.5">CoreOps Bot</h2> <p class="text-xs text-co-muted">python bot.py — Telegram polling</p></div> ${`<span class="text-xs text-co-muted" data-svelte-h="svelte-1ssclgc">Caricamento...</span>`}</div> <div class="mt-3 pt-3 border-t border-co-border" data-svelte-h="svelte-1a4rf7u"><p class="text-xs text-co-muted">Per avviare o fermare il bot usa il terminale SSH o
				<span class="font-mono text-co-accent">systemctl start/stop coreops</span>.</p></div></div>  <div class="card"><div class="flex items-center justify-between mb-3"><h2 class="text-sm font-medium" data-svelte-h="svelte-12qyhh6">Conversazioni recenti</h2> <button class="btn-ghost" ${"disabled"}><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"${add_attribute("class", "animate-spin", 0)}><path d="M23 4v6h-6M1 20v-6h6"></path><path d="M3.51 9a9 9 0 0114.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0020.49 15"></path></svg>
				Aggiorna</button></div> ${`<p class="text-xs text-co-muted py-4 text-center" data-svelte-h="svelte-d2cs6b">Caricamento...</p>`}</div></div>`;
});
export {
  Page as default
};
