<script lang="ts">
	import { onMount, onDestroy } from 'svelte';
	import { api } from '$lib/api';

	interface Process {
		user: string;
		pid: string;
		cpu: string;
		ram_mb: number;
		name: string;
		command: string;
	}

	const PROTECTED = new Set(['python', 'python3', 'uvicorn', 'nginx', 'sshd', 'systemd']);

	let processes: Process[] = [];
	let loading = true;
	let error = '';
	let lastUpdated = '';
	let interval: ReturnType<typeof setInterval>;

	// Modal state
	let confirmProc: Process | null = null;
	let killing = false;
	let killError = '';

	async function load() {
		try {
			const res = await api.get<{ processes: Process[] }>('/api/processes');
			processes = res.processes;
			lastUpdated = new Date().toLocaleTimeString('it-IT');
			error = '';
		} catch (e) {
			error = e instanceof Error ? e.message : 'Errore di rete';
		} finally {
			loading = false;
		}
	}

	onMount(() => {
		load();
		interval = setInterval(load, 15_000);
	});

	onDestroy(() => clearInterval(interval));

	function badgeColor(cpu: string): string {
		const n = parseFloat(cpu);
		if (n >= 50) return '#EF4444';
		if (n >= 20) return '#F59E0B';
		return '#00FFBB';
	}

	function truncate(s: string, n = 50): string {
		return s.length > n ? s.slice(0, n) + '…' : s;
	}

	function isProtected(proc: Process): boolean {
		return PROTECTED.has(proc.name.toLowerCase());
	}

	function openConfirm(proc: Process) {
		killError = '';
		confirmProc = proc;
	}

	function closeConfirm() {
		if (killing) return;
		confirmProc = null;
		killError = '';
	}

	async function doKill() {
		if (!confirmProc) return;
		killing = true;
		killError = '';
		try {
			await api.delete(`/api/processes/${confirmProc.pid}`);
			confirmProc = null;
			await load();
		} catch (e) {
			killError = e instanceof Error ? e.message : 'Errore durante il kill';
		} finally {
			killing = false;
		}
	}
</script>

<svelte:head>
	<title>CoreOps — Processi</title>
</svelte:head>

<!-- Header -->
<div class="flex items-center justify-between mb-4">
	<div>
		<h2 class="text-xs font-medium uppercase tracking-wider text-co-muted">Processi attivi</h2>
		{#if lastUpdated}
			<p class="text-[11px] text-co-muted mt-0.5">aggiornato {lastUpdated} · auto ogni 15s</p>
		{/if}
	</div>
	<button
		on:click={load}
		class="p-1 rounded text-co-muted hover:text-white transition-colors"
		disabled={loading}
		title="Aggiorna ora"
	>
		<svg
			width="13" height="13" viewBox="0 0 24 24" fill="none"
			stroke="currentColor" stroke-width="2"
			class="{loading ? 'animate-spin' : ''}"
		>
			<path d="M23 4v6h-6M1 20v-6h6"/>
			<path d="M3.51 9a9 9 0 0114.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0020.49 15"/>
		</svg>
	</button>
</div>

{#if error}
	<div class="card border border-red-900/40 text-red-400 text-sm py-4 text-center">{error}</div>
{:else if loading && processes.length === 0}
	<div class="card p-0 overflow-hidden animate-pulse">
		{#each [0,1,2,3,4,5] as _}
			<div class="flex gap-4 px-4 py-3 border-b border-co-border last:border-0">
				<div class="h-3 w-10 bg-co-border rounded"></div>
				<div class="h-3 w-20 bg-co-border rounded"></div>
				<div class="h-3 w-8  bg-co-border rounded"></div>
				<div class="h-3 w-12 bg-co-border rounded"></div>
				<div class="h-3 w-12 bg-co-border rounded"></div>
				<div class="h-3 flex-1 bg-co-border rounded"></div>
			</div>
		{/each}
	</div>
{:else}
	<div class="card p-0 overflow-hidden">
		<div class="overflow-x-auto">
			<table class="w-full text-xs">
				<thead>
					<tr class="border-b border-co-border">
						<th class="text-left text-co-muted font-medium px-4 py-2.5 whitespace-nowrap">PID</th>
						<th class="text-left text-co-muted font-medium px-4 py-2.5 whitespace-nowrap">Nome</th>
						<th class="text-left text-co-muted font-medium px-4 py-2.5 whitespace-nowrap">CPU%</th>
						<th class="text-left text-co-muted font-medium px-4 py-2.5 whitespace-nowrap">RAM (MB)</th>
						<th class="text-left text-co-muted font-medium px-4 py-2.5 whitespace-nowrap">Utente</th>
						<th class="text-left text-co-muted font-medium px-4 py-2.5">Comando</th>
						<th class="px-4 py-2.5"></th>
					</tr>
				</thead>
				<tbody>
					{#each processes as proc, i}
						{@const protected_ = isProtected(proc)}
						{@const color = badgeColor(proc.cpu)}
						<tr class="border-b border-co-border last:border-0 {i % 2 === 1 ? 'bg-white/[0.018]' : ''} hover:bg-white/[0.035] transition-colors">
							<td class="px-4 py-2.5 font-mono tabular-nums text-co-muted">{proc.pid}</td>
							<td class="px-4 py-2.5 font-medium text-white whitespace-nowrap">{proc.name}</td>
							<td class="px-4 py-2.5">
								<span
									class="inline-block font-mono tabular-nums text-[11px] font-semibold px-1.5 py-0.5 rounded"
									style="color:{color}; background-color:{color}1a"
								>{proc.cpu}</span>
							</td>
							<td class="px-4 py-2.5 font-mono tabular-nums text-co-muted">{proc.ram_mb}</td>
							<td class="px-4 py-2.5 text-co-muted whitespace-nowrap">{proc.user}</td>
							<td class="px-4 py-2.5 font-mono text-gray-400 max-w-xs" title={proc.command}>
								{truncate(proc.command)}
							</td>
							<td class="px-4 py-2.5">
								{#if protected_}
									<span
										class="text-[11px] px-2 py-1 rounded text-co-muted/40 border border-co-border cursor-not-allowed select-none"
										title="Processo di sistema protetto"
									>Kill</span>
								{:else}
									<button
										class="text-[11px] px-2 py-1 rounded border border-red-800/50 text-red-400 hover:bg-red-900/20 hover:border-red-700 transition-colors"
										on:click={() => openConfirm(proc)}
									>Kill</button>
								{/if}
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
			{#if processes.length === 0}
				<p class="text-co-muted text-xs text-center py-10">Nessun processo trovato</p>
			{/if}
		</div>
	</div>
{/if}

<!-- Confirmation modal -->
{#if confirmProc}
	<!-- svelte-ignore a11y-click-events-have-key-events a11y-no-static-element-interactions -->
	<div
		class="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm"
		on:click={closeConfirm}
	>
		<!-- svelte-ignore a11y-click-events-have-key-events a11y-no-static-element-interactions -->
		<div
			class="card w-80 max-w-[90vw] border border-co-border shadow-2xl"
			on:click|stopPropagation
		>
			<div class="flex items-center gap-2.5 mb-3">
				<span class="text-red-400 text-base">⚠</span>
				<h3 class="text-sm font-medium">Termina processo</h3>
			</div>

			<p class="text-xs text-co-muted leading-relaxed mb-4">
				Sei sicuro di voler terminare il processo
				<span class="text-white font-medium">{confirmProc.name}</span>
				(PID <span class="font-mono text-white">{confirmProc.pid}</span>)?
			</p>

			{#if killError}
				<p class="text-xs text-red-400 bg-red-900/20 rounded px-3 py-2 mb-4 border border-red-900/40">
					{killError}
				</p>
			{/if}

			<div class="flex justify-end gap-2">
				<button
					class="text-xs px-3 py-1.5 rounded border border-co-border text-co-muted hover:text-white hover:border-white/20 transition-colors"
					on:click={closeConfirm}
					disabled={killing}
				>Annulla</button>
				<button
					class="text-xs px-3 py-1.5 rounded bg-red-700/80 hover:bg-red-600 text-white border border-red-700 transition-colors disabled:opacity-50"
					on:click={doKill}
					disabled={killing}
				>{killing ? 'Terminando…' : 'Termina'}</button>
			</div>
		</div>
	</div>
{/if}
