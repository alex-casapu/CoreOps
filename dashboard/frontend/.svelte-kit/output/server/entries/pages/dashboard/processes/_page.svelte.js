import { c as create_ssr_component, d as add_attribute } from "../../../../chunks/ssr.js";
import "../../../../chunks/user.js";
const Page = create_ssr_component(($$result, $$props, $$bindings, slots) => {
  return `${$$result.head += `<!-- HEAD_svelte-17mac07_START -->${$$result.title = `<title>CoreOps — Processi</title>`, ""}<!-- HEAD_svelte-17mac07_END -->`, ""} <div class="flex items-center justify-between mb-4"><div><h2 class="text-sm font-medium" data-svelte-h="svelte-zv187p">Processi attivi</h2> ${``}</div> <button class="btn-ghost" ${"disabled"}><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"${add_attribute("class", "animate-spin", 0)}><path d="M23 4v6h-6M1 20v-6h6"></path><path d="M3.51 9a9 9 0 0114.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0020.49 15"></path></svg>
		Aggiorna</button></div> ${`${`<div class="card text-co-muted text-sm text-center py-12" data-svelte-h="svelte-p3aykf">Caricamento...</div>`}`}`;
});
export {
  Page as default
};
