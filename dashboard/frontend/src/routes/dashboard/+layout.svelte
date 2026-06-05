<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/stores';
	import { userStore } from '$lib/stores/user';

	const navItems = [
		{
			href: '/dashboard',
			label: 'Overview',
			icon: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/></svg>`
		},
		{
			href: '/dashboard/processes',
			label: 'Processes',
			icon: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><rect x="4" y="4" width="16" height="16" rx="1"/><rect x="9" y="9" width="6" height="6"/><line x1="9" y1="2" x2="9" y2="4"/><line x1="15" y1="2" x2="15" y2="4"/><line x1="9" y1="20" x2="9" y2="22"/><line x1="15" y1="20" x2="15" y2="22"/><line x1="2" y1="9" x2="4" y2="9"/><line x1="2" y1="15" x2="4" y2="15"/><line x1="20" y1="9" x2="22" y2="9"/><line x1="20" y1="15" x2="22" y2="15"/></svg>`
		},
		{
			href: '/dashboard/deployments',
			label: 'Deploy',
			icon: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M12 19V5m0 0L5 12m7-7l7 7"/></svg>`
		},
		{
			href: '/dashboard/agents',
			label: 'Agent',
			icon: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M12 2a7 7 0 017 7 7 7 0 01-7 7 7 7 0 01-7-7 7 7 0 017-7z"/><path d="M12 16v6"/><path d="M8 22h8"/></svg>`
		}
	];

	function isActive(href: string, currentPath: string): boolean {
		if (href === '/dashboard') return currentPath === '/dashboard';
		return currentPath.startsWith(href);
	}

	function logout() {
		userStore.clear();
		goto('/login');
	}

	onMount(() => {
		userStore.load();
		const unsub = userStore.subscribe((state) => {
			if (!state) goto('/login', { replaceState: true });
		});
		return unsub;
	});

	$: currentPath = $page.url.pathname;
	$: user = $userStore?.user;
</script>

<div class="flex h-screen bg-co-bg overflow-hidden">

	<!-- ── Sidebar ──────────────────────────────────────────────────────────── -->
	<aside class="w-48 flex flex-col border-r border-co-border shrink-0">

		<!-- Brand -->
		<div class="px-4 h-14 flex items-center gap-3 border-b border-co-border">
			<span class="font-mono font-bold text-base leading-none" style="letter-spacing:-2px; color:#f0f0ee">&lt;*</span>
			<div class="flex flex-col">
				<span class="font-mono font-bold text-xs leading-none" style="letter-spacing:0.04em">COREOPS</span>
				<span class="font-mono text-[9px] text-co-subtle leading-none mt-0.5" style="letter-spacing:0.1em">BETA</span>
			</div>
		</div>

		<!-- Nav -->
		<nav class="flex-1 px-2 py-3 space-y-px overflow-y-auto">
			{#each navItems as item}
				<a
					href={item.href}
					class="flex items-center gap-2.5 px-3 py-2 font-mono text-xs transition-colors
					       {isActive(item.href, currentPath)
						       ? 'bg-white/5 text-white border-l-2 border-co-accent'
						       : 'text-co-subtle hover:text-white hover:bg-white/[0.03] border-l-2 border-transparent'}"
					style="letter-spacing:0.04em"
				>
					<span class="shrink-0 opacity-70">{@html item.icon}</span>
					{item.label}
				</a>
			{/each}
		</nav>

		<!-- Divider + meta -->
		<div class="px-4 py-4 border-t border-co-border space-y-3">
			{#if user}
				<div>
					<p class="font-mono text-[10px] text-co-subtle truncate" style="letter-spacing:0.04em">{user.email}</p>
					<p class="font-mono text-[9px] uppercase tracking-widest text-co-accent/70 mt-0.5">{user.role}</p>
				</div>
			{/if}
			<button
				on:click={logout}
				class="font-mono text-[10px] text-co-subtle hover:text-white transition-colors flex items-center gap-1.5"
				style="letter-spacing:0.04em"
			>
				<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5">
					<path d="M9 21H5a2 2 0 01-2-2V5a2 2 0 012-2h4M16 17l5-5-5-5M21 12H9"/>
				</svg>
				Logout
			</button>
		</div>
	</aside>

	<!-- ── Main ─────────────────────────────────────────────────────────────── -->
	<div class="flex-1 flex flex-col min-w-0">

		<!-- Topbar -->
		<header class="h-14 flex items-center justify-between px-6 border-b border-co-border shrink-0">
			<div class="flex items-center gap-3">
				<span class="font-mono text-[10px] text-co-subtle uppercase tracking-widest">
					{navItems.find(n => isActive(n.href, currentPath))?.label ?? 'Dashboard'}
				</span>
			</div>
			<div class="flex items-center gap-4">
				<span class="font-mono text-[10px] text-co-subtle uppercase tracking-widest">VPS</span>
				<span class="flex items-center gap-1.5 font-mono text-[10px] text-co-green uppercase" style="letter-spacing:0.1em">
					<span class="w-1.5 h-1.5 rounded-full bg-co-green animate-pulse"></span>ONLINE
				</span>
			</div>
		</header>

		<!-- Content -->
		<main class="flex-1 overflow-y-auto p-6">
			<slot />
		</main>
	</div>
</div>
