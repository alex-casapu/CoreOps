<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/stores';
	import { userStore } from '$lib/stores/user';

	const navItems = [
		{
			href: '/dashboard',
			label: 'Overview',
			icon: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/></svg>`
		},
		{
			href: '/dashboard/processes',
			label: 'Processi',
			icon: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><line x1="9" y1="2" x2="9" y2="4"/><line x1="15" y1="2" x2="15" y2="4"/><line x1="9" y1="20" x2="9" y2="22"/><line x1="15" y1="20" x2="15" y2="22"/><line x1="2" y1="9" x2="4" y2="9"/><line x1="2" y1="15" x2="4" y2="15"/><line x1="20" y1="9" x2="22" y2="9"/><line x1="20" y1="15" x2="22" y2="15"/></svg>`
		},
		{
			href: '/dashboard/deployments',
			label: 'Deployment',
			icon: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 19V5m0 0L5 12m7-7l7 7"/></svg>`
		},
		{
			href: '/dashboard/agents',
			label: 'Agenti',
			icon: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="11" width="18" height="10" rx="2"/><circle cx="12" cy="5" r="2"/><path d="M12 7v4"/><circle cx="8" cy="16" r="1" fill="currentColor"/><circle cx="16" cy="16" r="1" fill="currentColor"/></svg>`
		}
	];

	function isActive(href: string, currentPath: string): boolean {
		if (href === '/dashboard') return currentPath === '/dashboard';
		return currentPath.startsWith(href);
	}

	function currentLabel(path: string): string {
		return navItems.find((n) => isActive(n.href, path))?.label ?? 'Dashboard';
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
	<!-- Sidebar -->
	<aside class="w-52 flex flex-col border-r border-co-border shrink-0">
		<!-- Brand -->
		<div class="px-4 h-14 flex items-center border-b border-co-border">
			<span class="font-semibold tracking-tight text-sm">CoreOps</span>
			<span class="ml-1.5 text-[10px] px-1.5 py-0.5 rounded bg-co-accent/20 text-co-accent font-medium">BETA</span>
		</div>

		<!-- Nav -->
		<nav class="flex-1 px-2 py-3 space-y-0.5 overflow-y-auto">
			{#each navItems as item}
				<a
					href={item.href}
					class="flex items-center gap-2.5 px-3 py-2 rounded-md text-sm transition-colors
					       {isActive(item.href, currentPath)
						       ? 'bg-co-accent/15 text-co-accent'
						       : 'text-co-muted hover:text-white hover:bg-white/5'}"
				>
					<span class="shrink-0">{@html item.icon}</span>
					{item.label}
				</a>
			{/each}
		</nav>

		<!-- User -->
		<div class="px-4 py-4 border-t border-co-border">
			{#if user}
				<p class="text-xs text-co-muted truncate mb-1">{user.email}</p>
				<p class="text-[10px] text-co-accent/80 mb-3 capitalize">{user.role}</p>
			{/if}
			<button
				on:click={logout}
				class="text-xs text-co-muted hover:text-white transition-colors flex items-center gap-1.5"
			>
				<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
					<path d="M9 21H5a2 2 0 01-2-2V5a2 2 0 012-2h4M16 17l5-5-5-5M21 12H9"/>
				</svg>
				Logout
			</button>
		</div>
	</aside>

	<!-- Main -->
	<div class="flex-1 flex flex-col min-w-0">
		<!-- Topbar -->
		<header class="h-14 flex items-center justify-between px-6 border-b border-co-border shrink-0">
			<h1 class="text-sm font-medium">{currentLabel(currentPath)}</h1>
			<div class="flex items-center gap-2 text-xs text-co-muted">
				<span class="w-1.5 h-1.5 rounded-full bg-co-green animate-pulse"></span>
				VPS online
			</div>
		</header>

		<!-- Content -->
		<main class="flex-1 overflow-y-auto p-6">
			<slot />
		</main>
	</div>
</div>
