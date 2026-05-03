<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '$lib/api';

	interface Deployment {
		name: string;
		status: string;
	}

	let deployments: Deployment[] = [];
	let loading = true;
	let error = '';

	let logsOpen: string | null = null;
	let logsContent = '';
	let logsLoading = false;
	let actionLoading: string | null = null;

	async function load() {
		loading = true;
		error = '';
		try {
			const res = await api.get<{ deployments: Deployment[] }>('/api/deployments');
			deployments = res.deployments;
		} catch (e) {
			error = e instanceof Error ? e.message : 'Errore di rete';
		} finally {
			loading = false;
		}
	}

	async function action(name: string, act: 'start' | 'stop' | 'restart') {
		actionLoading = `${name}-${act}`;
		try {
			await api.post(`/api/deployments/${name}/${act}`);
			await load();
		} catch (e) {
			alert(`Errore: ${e instanceof Error ? e.message : e}`);
		} finally {
			actionLoading = null;
		}
	}

	async function toggleLogs(name: string) {
		if (logsOpen === name) {
			logsOpen = null;
			return;
		}
		logsOpen = name;
		logsContent = '';
		logsLoading = true;
		try {
			const res = await api.get<{ logs: string }>(`/api/deployments/${name}/logs?lines=80`);
			logsContent = res.logs;
		} catch {
			logsContent = 'Impossibile caricare i log.';
		} finally {
			logsLoading = false;
		}
	}

	onMount(load);

	function statusBadge(status: string) {
		if (status === 'active') return 'badge-green';
		if (['failed', 'error'].includes(status)) return 'badge-red';
		return 'badge-muted';
	}

	function statusDot(status: string) {
		if (status === 'active') return 'bg-co-green';
		if (['failed', 'error'].includes(status)) return 'bg-red-500';
		return 'bg-co-muted';
	}
</script>

<svelte:head>
	<title>CoreOps — Deployment</title>
</svelte:head>

<div class="flex items-center justify-between mb-4">
	<h2 class="text-sm font-medium">App deployate</h2>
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
{:else if deployments.length === 0}
	<div class="card text-center py-12">
		<p class="text-co-muted text-sm">Nessun deployment attivo.</p>
		<p class="text-xs text-co-muted mt-1">Usa il bot Telegram: <span class="font-mono text-co-accent">deploya https://github.com/…</span></p>
	</div>
{:else}
	<div class="space-y-2">
		{#each deployments as dep}
			<div class="card">
				<!-- Header -->
				<div class="flex items-center justify-between">
					<div class="flex items-center gap-3">
						<span class="w-2 h-2 rounded-full shrink-0 {statusDot(dep.status)}"></span>
						<span class="font-medium text-sm">{dep.name}</span>
						<span class="badge {statusBadge(dep.status)}">{dep.status}</span>
					</div>

					<div class="flex items-center gap-1.5">
						{#if dep.status === 'active'}
							<button
								on:click={() => action(dep.name, 'restart')}
								disabled={!!actionLoading}
								class="btn-ghost"
							>
								{actionLoading === `${dep.name}-restart` ? '...' : 'Restart'}
							</button>
							<button
								on:click={() => action(dep.name, 'stop')}
								disabled={!!actionLoading}
								class="btn-danger"
							>
								{actionLoading === `${dep.name}-stop` ? '...' : 'Stop'}
							</button>
						{:else}
							<button
								on:click={() => action(dep.name, 'start')}
								disabled={!!actionLoading}
								class="btn-primary"
							>
								{actionLoading === `${dep.name}-start` ? '...' : 'Avvia'}
							</button>
						{/if}

						<button
							on:click={() => toggleLogs(dep.name)}
							class="btn-ghost"
						>
							<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
								<path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/><path d="M14 2v6h6M16 13H8M16 17H8M10 9H8"/>
							</svg>
							Log
						</button>
					</div>
				</div>

				<!-- Logs -->
				{#if logsOpen === dep.name}
					<div class="mt-3 pt-3 border-t border-co-border">
						{#if logsLoading}
							<p class="text-xs text-co-muted font-mono">Caricamento log...</p>
						{:else}
							<pre class="text-xs text-gray-300 font-mono whitespace-pre-wrap overflow-x-auto max-h-64 overflow-y-auto">{logsContent || '(nessun output)'}</pre>
						{/if}
					</div>
				{/if}
			</div>
		{/each}
	</div>
{/if}
