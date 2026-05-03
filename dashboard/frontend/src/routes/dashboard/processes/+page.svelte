<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '$lib/api';

	interface Process {
		user: string;
		pid: string;
		cpu: string;
		mem: string;
		command: string;
	}

	let processes: Process[] = [];
	let loading = true;
	let error = '';
	let lastUpdated = '';

	async function load() {
		loading = true;
		error = '';
		try {
			const res = await api.get<{ processes: Process[] }>('/api/processes');
			processes = res.processes;
			lastUpdated = new Date().toLocaleTimeString('it-IT');
		} catch (e) {
			error = e instanceof Error ? e.message : 'Errore di rete';
		} finally {
			loading = false;
		}
	}

	onMount(load);

	function cpuColor(cpu: string) {
		const n = parseFloat(cpu);
		if (n >= 50) return 'text-red-400';
		if (n >= 20) return 'text-yellow-400';
		return 'text-white';
	}

	function truncate(cmd: string, n = 60) {
		return cmd.length > n ? cmd.slice(0, n) + '…' : cmd;
	}
</script>

<svelte:head>
	<title>CoreOps — Processi</title>
</svelte:head>

<div class="flex items-center justify-between mb-4">
	<div>
		<h2 class="text-sm font-medium">Processi attivi</h2>
		{#if lastUpdated}
			<p class="text-xs text-co-muted mt-0.5">aggiornato {lastUpdated}</p>
		{/if}
	</div>
	<button on:click={load} class="btn-ghost" disabled={loading}>
		<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" class="{loading ? 'animate-spin' : ''}">
			<path d="M23 4v6h-6M1 20v-6h6"/><path d="M3.51 9a9 9 0 0114.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0020.49 15"/>
		</svg>
		Aggiorna
	</button>
</div>

{#if error}
	<div class="card border-red-900/40 text-red-400 text-sm">{error}</div>
{:else if loading}
	<div class="card text-co-muted text-sm text-center py-12">Caricamento...</div>
{:else}
	<div class="card p-0 overflow-hidden">
		<table class="w-full text-xs">
			<thead>
				<tr class="border-b border-co-border">
					<th class="text-left text-co-muted font-medium px-4 py-2.5">USER</th>
					<th class="text-left text-co-muted font-medium px-4 py-2.5">PID</th>
					<th class="text-left text-co-muted font-medium px-4 py-2.5">CPU%</th>
					<th class="text-left text-co-muted font-medium px-4 py-2.5">MEM%</th>
					<th class="text-left text-co-muted font-medium px-4 py-2.5">COMANDO</th>
					<th class="px-4 py-2.5"></th>
				</tr>
			</thead>
			<tbody class="divide-y divide-co-border">
				{#each processes as proc}
					<tr class="hover:bg-white/[0.02] transition-colors">
						<td class="px-4 py-2 text-co-muted">{proc.user}</td>
						<td class="px-4 py-2 font-mono tabular-nums">{proc.pid}</td>
						<td class="px-4 py-2 font-mono tabular-nums {cpuColor(proc.cpu)}">{proc.cpu}</td>
						<td class="px-4 py-2 font-mono tabular-nums">{proc.mem}</td>
						<td class="px-4 py-2 font-mono text-gray-300" title={proc.command}>{truncate(proc.command)}</td>
						<td class="px-4 py-2">
							<button
								class="btn-danger opacity-40 cursor-not-allowed"
								disabled
								title="Usa l'agent Telegram per killare processi"
							>
								Kill
							</button>
						</td>
					</tr>
				{/each}
			</tbody>
		</table>
		{#if processes.length === 0}
			<p class="text-co-muted text-xs text-center py-8">Nessun processo trovato</p>
		{/if}
	</div>
{/if}
