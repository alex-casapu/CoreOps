import { c as create_ssr_component, a as subscribe, b as each, e as escape, d as add_attribute } from "../../../chunks/ssr.js";
import "@sveltejs/kit/internal";
import "../../../chunks/exports.js";
import "../../../chunks/utils.js";
import "@sveltejs/kit/internal/server";
import { p as page } from "../../../chunks/stores.js";
import { u as userStore } from "../../../chunks/user.js";
function isActive(href, currentPath2) {
  if (href === "/dashboard") return currentPath2 === "/dashboard";
  return currentPath2.startsWith(href);
}
const Layout = create_ssr_component(($$result, $$props, $$bindings, slots) => {
  let currentPath;
  let user;
  let $userStore, $$unsubscribe_userStore;
  let $page, $$unsubscribe_page;
  $$unsubscribe_userStore = subscribe(userStore, (value) => $userStore = value);
  $$unsubscribe_page = subscribe(page, (value) => $page = value);
  const navItems = [
    {
      href: "/dashboard",
      label: "Overview",
      icon: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/></svg>`
    },
    {
      href: "/dashboard/processes",
      label: "Processi",
      icon: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><line x1="9" y1="2" x2="9" y2="4"/><line x1="15" y1="2" x2="15" y2="4"/><line x1="9" y1="20" x2="9" y2="22"/><line x1="15" y1="20" x2="15" y2="22"/><line x1="2" y1="9" x2="4" y2="9"/><line x1="2" y1="15" x2="4" y2="15"/><line x1="20" y1="9" x2="22" y2="9"/><line x1="20" y1="15" x2="22" y2="15"/></svg>`
    },
    {
      href: "/dashboard/deployments",
      label: "Deployment",
      icon: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 19V5m0 0L5 12m7-7l7 7"/></svg>`
    },
    {
      href: "/dashboard/agents",
      label: "Agenti",
      icon: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="11" width="18" height="10" rx="2"/><circle cx="12" cy="5" r="2"/><path d="M12 7v4"/><circle cx="8" cy="16" r="1" fill="currentColor"/><circle cx="16" cy="16" r="1" fill="currentColor"/></svg>`
    }
  ];
  function currentLabel(path) {
    return navItems.find((n) => isActive(n.href, path))?.label ?? "Dashboard";
  }
  currentPath = $page.url.pathname;
  user = $userStore?.user;
  $$unsubscribe_userStore();
  $$unsubscribe_page();
  return `<div class="flex h-screen bg-co-bg overflow-hidden"> <aside class="w-52 flex flex-col border-r border-co-border shrink-0"> <div class="px-4 h-14 flex items-center border-b border-co-border" data-svelte-h="svelte-16a1cmk"><span class="font-semibold tracking-tight text-sm">CoreOps</span> <span class="ml-1.5 text-[10px] px-1.5 py-0.5 rounded bg-co-accent/20 text-co-accent font-medium">BETA</span></div>  <nav class="flex-1 px-2 py-3 space-y-0.5 overflow-y-auto">${each(navItems, (item) => {
    return `<a${add_attribute("href", item.href, 0)} class="${"flex items-center gap-2.5 px-3 py-2 rounded-md text-sm transition-colors " + escape(
      isActive(item.href, currentPath) ? "bg-co-accent/15 text-co-accent" : "text-co-muted hover:text-white hover:bg-white/5",
      true
    )}"><span class="shrink-0"><!-- HTML_TAG_START -->${item.icon}<!-- HTML_TAG_END --></span> ${escape(item.label)} </a>`;
  })}</nav>  <div class="px-4 py-4 border-t border-co-border">${user ? `<p class="text-xs text-co-muted truncate mb-1">${escape(user.email)}</p> <p class="text-[10px] text-co-accent/80 mb-3 capitalize">${escape(user.role)}</p>` : ``} <button class="text-xs text-co-muted hover:text-white transition-colors flex items-center gap-1.5" data-svelte-h="svelte-yw11mi"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 21H5a2 2 0 01-2-2V5a2 2 0 012-2h4M16 17l5-5-5-5M21 12H9"></path></svg>
				Logout</button></div></aside>  <div class="flex-1 flex flex-col min-w-0"> <header class="h-14 flex items-center justify-between px-6 border-b border-co-border shrink-0"><h1 class="text-sm font-medium">${escape(currentLabel(currentPath))}</h1> <div class="flex items-center gap-2 text-xs text-co-muted" data-svelte-h="svelte-1nyf0xo"><span class="w-1.5 h-1.5 rounded-full bg-co-green animate-pulse"></span>
				VPS online</div></header>  <main class="flex-1 overflow-y-auto p-6">${slots.default ? slots.default({}) : ``}</main></div></div>`;
});
export {
  Layout as default
};
