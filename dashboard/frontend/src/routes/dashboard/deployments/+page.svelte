<script lang="ts">
	import { onMount, onDestroy, tick } from 'svelte';
	import { api } from '$lib/api';

	interface Deployment {
		name: string;
		status: string;
		port: number | null;
		url: string | null;
	}

	// ── State ─────────────────────────────────────────────────────────────────

	let deployments: Deployment[] = [];
	let loading = true;
	let error = '';

	// Per-card action loading: key = "{name}-{action}"
	let actionLoading: Record<string, boolean> = {};

	// Deploy form
	let deployUrl = '';
	let deployDomain = '';
	let deployPort = '';
	let deploying = false;
	let deployMsg = '';
	let deployMsgType: 'info' | 'error' = 'info';
	let pollTimer: ReturnType<typeof setInterval> | null = null;

	// Log modal
	let logsModal: { name: string; content: string; loading: boolean } | null = null;
	let logsEl: HTMLPreElement | undefined;

	// Delete confirm modal
	let deleteTarget: Deployment | null = null;
	let deleting = false;
	let deleteError = '';

	// ── Data loading ──────────────────────────────────────────────────────────

	async function load() {
		try {
			const res = await api.get<{ deployments: Deployment[] }>('/api/deployments');
			deployments = res.deployments;
			error = '';
		} catch (e) {
			error = e instanceof Error ? e.message : 'Errore di rete';
		} finally {
			loading = false;
		}
	}

	onMount(load);
	onDestroy(() => { if (pollTimer) clearInterval(pollTimer); });

	// ── Deploy form ───────────────────────────────────────────────────────────

	function repoName(url: string): string {
		return url.trim().replace(/\/$/, '').split('/').pop()?.replace(/\.git$/, '') ?? '';
	}

	async function deployApp() {
		const url = deployUrl.trim();
		if (!url) return;
		const name = repoName(url);
		deploying = true;
		deployMsg = '';
		deployMsgType = 'info';
		if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }

		try {
			await api.post('/api/deployments', {
				github_url: url,
				domain: deployDomain.trim() || undefined,
				port: deployPort ? parseInt(deployPort) : undefined
			});

			deployMsg = `Deploy di "${name}" avviato — monitora l'Activity Feed per i progressi.`;
			deployMsgType = 'info';
			deployUrl = '';
			deployDomain = '';
			deployPort = '';

			// Poll every 3s until the new deployment appears (max ~2 min)
			let polls = 0;
			pollTimer = setInterval(async () => {
				polls++;
				await load();
				const appeared = deployments.find((d) => d.name === name);
				if (appeared || polls > 40) {
					if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
					if (appeared) deployMsg = `"${name}" deployato con successo.`;
				}
			}, 3000);
		} catch (e) {
			deployMsg = e instanceof Error ? e.message : 'Errore avvio deploy';
			deployMsgType = 'error';
		} finally {
			deploying = false;
		}
	}

	// ── Card actions ──────────────────────────────────────────────────────────

	async function cardAction(name: string, act: 'stop' | 'restart') {
		const key = `${name}-${act}`;
		actionLoading = { ...actionLoading, [key]: true };
		try {
			await api.post(`/api/deployments/${name}/${act}`);
			await load();
		} catch (e) {
			// surface inline? for now just reload
		} finally {
			const { [key]: _, ...rest } = actionLoading;
			actionLoading = rest;
		}
	}

	// ── Log modal ─────────────────────────────────────────────────────────────

	async function openLogs(name: string) {
		logsModal = { name, content: '', loading: true };
		try {
			const res = await api.get<{ logs: string }>(`/api/deployments/${name}/logs?lines=100`);
			logsModal = { name, content: res.logs || '(nessun output)', loading: false };
			await tick();
			if (logsEl) logsEl.scrollTop = logsEl.scrollHeight;
		} catch {
			logsModal = { name, content: 'Impossibile caricare i log.', loading: false };
		}
	}

	function closeLogs() { logsModal = null; }

	// ── Delete modal ──────────────────────────────────────────────────────────

	function openDelete(dep: Deployment) {
		deleteTarget = dep;
		deleteError = '';
		deleting = false;
	}

	function closeDelete() {
		if (deleting) return;
		deleteTarget = null;
		deleteError = '';
	}

	async function doDelete() {
		if (!deleteTarget) return;
		deleting = true;
		deleteError = '';
		try {
			await api.delete(`/api/deployments/${deleteTarget.name}`);
			deleteTarget = null;
			await load();
		} catch (e) {
			deleteError = e instanceof Error ? e.message : 'Errore eliminazione';
		} finally {
			deleting = false;
		}
	}

	// ── Helpers ───────────────────────────────────────────────────────────────

	function statusColor(s: string): string {
		if (s === 'active')  return '#00FFBB';
		if (s === 'failed')  return '#EF4444';
		return '#6B7280';
	}

	function statusBg(s: string): string {
		if (s === 'active')  return '#00FFBB1a';
		if (s === 'failed')  return '#EF44441a';
		return '#6B72801a';
	}

	function isLoading(name: string, act: string): boolean {
		return !!actionLoading[`${name}-${act}`];
	}

	function anyLoading(name: string): boolean {
		return ['stop', 'restart'].some((a) => isLoading(name, a));
	}
</script>

<svelte:head>
	<title>CoreOps — Deployment</title>
</svelte:head>

<!-- ── Deploy form ─────────────────────────────────────────────────────────── -->
<div class="card mb-5">
	<h2 class="text-xs font-medium uppercase tracking-wider text-co-muted mb-3">Nuova app</h2>

	<div class="flex flex-col gap-2">
		<div class="flex gap-2">
			<input
				bind:value={deployUrl}
				type="url"
				placeholder="https://github.com/utente/repo"
				class="flex-1 bg-co-bg border border-co-border rounded-md px-3 py-1.5 text-xs
				       text-white placeholder-co-muted/50 focus:outline-none focus:border-co-accent/60
				       focus:ring-1 focus:ring-co-accent/30 transition-colors"
				disabled={deploying}
				on:keydown={(e) => e.key === 'Enter' && deployApp()}
			/>
		</div>

		<div class="flex gap-2">
			<input
				bind:value={deployDomain}
				type="text"
				placeholder="dominio (es. myapp.yourdomain.com) — opzionale"
				class="flex-1 bg-co-bg border border-co-border rounded-md px-3 py-1.5 text-xs
				       text-white placeholder-co-muted/50 focus:outline-none focus:border-co-accent/60
				       focus:ring-1 focus:ring-co-accent/30 transition-colors"
				disabled={deploying}
			/>
			<input
				bind:value={deployPort}
				type="number"
				placeholder="porta"
				class="w-24 bg-co-bg border border-co-border rounded-md px-3 py-1.5 text-xs
				       text-white placeholder-co-muted/50 focus:outline-none focus:border-co-accent/60
				       focus:ring-1 focus:ring-co-accent/30 transition-colors"
				disabled={deploying}
			/>
			<button
				on:click={deployApp}
				disabled={deploying || !deployUrl.trim()}
				class="btn-primary shrink-0 disabled:opacity-40 disabled:cursor-not-allowed"
			>
				{#if deploying}
					<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" class="animate-spin">
						<path d="M23 4v6h-6M1 20v-6h6"/>
						<path d="M3.51 9a9 9 0 0114.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0020.49 15"/>
					</svg>
					Deployando…
				{:else}
					<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
						<path d="M12 19V5m0 0L5 12m7-7l7 7"/>
					</svg>
					Deploy
				{/if}
			</button>
		</div>
	</div>

	{#if deployMsg}
		<p class="text-xs mt-2 {deployMsgType === 'error' ? 'text-red-400' : 'text-co-accent'}">
			{deployMsg}
		</p>
	{/if}
</div>

<!-- ── App list header ─────────────────────────────────────────────────────── -->
<div class="flex items-center justify-between mb-3">
	<h2 class="text-xs font-medium uppercase tracking-wider text-co-muted">App deployate</h2>
	<button
		on:click={load}
		class="p-1 rounded text-co-muted hover:text-white transition-colors"
		disabled={loading}
		title="Aggiorna"
	>
		<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" class="{loading ? 'animate-spin' : ''}">
			<path d="M23 4v6h-6M1 20v-6h6"/>
			<path d="M3.51 9a9 9 0 0114.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0020.49 15"/>
		</svg>
	</button>
</div>

<!-- ── App list ────────────────────────────────────────────────────────────── -->
{#if error}
	<div class="card border border-red-900/40 text-red-400 text-sm text-center py-4">{error}</div>
{:else if loading && deployments.length === 0}
	<div class="space-y-2">
		{#each [0, 1] as _}
			<div class="card animate-pulse">
				<div class="flex items-center justify-between">
					<div class="flex items-center gap-3">
						<div class="w-2 h-2 rounded-full bg-co-border"></div>
						<div class="h-3 w-24 bg-co-border rounded"></div>
						<div class="h-5 w-14 bg-co-border rounded-full"></div>
					</div>
					<div class="flex gap-2">
						<div class="h-6 w-14 bg-co-border rounded-md"></div>
						<div class="h-6 w-14 bg-co-border rounded-md"></div>
						<div class="h-6 w-10 bg-co-border rounded-md"></div>
					</div>
				</div>
			</div>
		{/each}
	</div>
{:else if deployments.length === 0}
	<div class="card text-center py-10">
		<p class="text-co-muted text-sm">Nessun deployment attivo.</p>
		<p class="text-xs text-co-muted mt-1">
			Incolla un URL GitHub nel form qui sopra oppure usa il bot:
			<span class="font-mono text-co-accent">deploya https://github.com/…</span>
		</p>
	</div>
{:else}
	<div class="space-y-2.5">
		{#each deployments as dep (dep.name)}
			{@const busy = anyLoading(dep.name)}
			<div class="card">
				<!-- Top row: name + badge + port/url + actions -->
				<div class="flex items-start justify-between gap-4 flex-wrap">
					<!-- Left: identity -->
					<div class="flex items-center gap-3 min-w-0">
						<span
							class="w-2 h-2 rounded-full shrink-0 {dep.status === 'active' ? 'animate-pulse' : ''}"
							style="background-color:{statusColor(dep.status)}"
						></span>
						<span class="font-medium text-sm truncate">{dep.name}</span>
						<span
							class="text-[11px] font-medium px-2 py-0.5 rounded-full shrink-0"
							style="color:{statusColor(dep.status)}; background-color:{statusBg(dep.status)}"
						>{dep.status}</span>
					</div>

					<!-- Right: actions -->
					<div class="flex items-center gap-1.5 shrink-0">
						{#if dep.status === 'active'}
							<button
								class="btn-ghost"
								disabled={busy}
								on:click={() => cardAction(dep.name, 'restart')}
							>
								{#if isLoading(dep.name, 'restart')}
									<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" class="animate-spin"><path d="M23 4v6h-6M1 20v-6h6"/><path d="M3.51 9a9 9 0 0114.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0020.49 15"/></svg>
								{:else}
									<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M23 4v6h-6M1 20v-6h6"/><path d="M3.51 9a9 9 0 0114.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0020.49 15"/></svg>
								{/if}
								Restart
							</button>
							<button
								class="btn-ghost"
								disabled={busy}
								on:click={() => cardAction(dep.name, 'stop')}
							>
								{isLoading(dep.name, 'stop') ? '…' : 'Stop'}
							</button>
						{:else}
							<button
								class="btn-primary"
								disabled={busy}
								on:click={() => cardAction(dep.name, 'restart')}
							>
								{isLoading(dep.name, 'restart') ? '…' : 'Avvia'}
							</button>
						{/if}

						<button
							class="btn-ghost"
							on:click={() => openLogs(dep.name)}
						>
							<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
								<path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/>
								<path d="M14 2v6h6M16 13H8M16 17H8M10 9H8"/>
							</svg>
							Log
						</button>

						<button
							class="btn-danger"
							disabled={busy}
							on:click={() => openDelete(dep)}
						>
							<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
								<polyline points="3 6 5 6 21 6"/>
								<path d="M19 6l-1 14a2 2 0 01-2 2H8a2 2 0 01-2-2L5 6"/>
								<path d="M10 11v6M14 11v6"/>
								<path d="M9 6V4a1 1 0 011-1h4a1 1 0 011 1v2"/>
							</svg>
							Elimina
						</button>
					</div>
				</div>

				<!-- Bottom row: port + url -->
				{#if dep.port || dep.url}
					<div class="flex items-center gap-4 mt-2.5 pt-2.5 border-t border-co-border">
						{#if dep.port}
							<span class="text-[11px] text-co-muted">
								Porta: <span class="font-mono text-white">{dep.port}</span>
							</span>
						{/if}
						{#if dep.url}
							<a
								href={dep.url}
								target="_blank"
								rel="noopener noreferrer"
								class="text-[11px] text-co-accent hover:underline flex items-center gap-1"
							>
								{dep.url}
								<svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
									<path d="M18 13v6a2 2 0 01-2 2H5a2 2 0 01-2-2V8a2 2 0 012-2h6"/>
									<polyline points="15 3 21 3 21 9"/>
									<line x1="10" y1="14" x2="21" y2="3"/>
								</svg>
							</a>
						{/if}
					</div>
				{/if}
			</div>
		{/each}
	</div>
{/if}

<!-- ── Log modal ───────────────────────────────────────────────────────────── -->
{#if logsModal}
	<!-- svelte-ignore a11y-click-events-have-key-events a11y-no-static-element-interactions -->
	<div
		class="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4"
		on:click={closeLogs}
	>
		<!-- svelte-ignore a11y-click-events-have-key-events a11y-no-static-element-interactions -->
		<div
			class="bg-co-surface border border-co-border rounded-lg shadow-2xl flex flex-col
			       w-full max-w-3xl"
			style="max-height: min(80vh, 700px)"
			on:click|stopPropagation
		>
			<!-- Header -->
			<div class="flex items-center justify-between px-4 py-3 border-b border-co-border shrink-0">
				<div class="flex items-center gap-2">
					<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" class="text-co-muted">
						<path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/>
						<path d="M14 2v6h6M16 13H8M16 17H8M10 9H8"/>
					</svg>
					<span class="text-sm font-medium">Log — <span class="font-mono text-co-accent">{logsModal.name}</span></span>
				</div>
				<button
					on:click={closeLogs}
					class="text-co-muted hover:text-white transition-colors p-1 rounded"
				>
					<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
						<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>
					</svg>
				</button>
			</div>

			<!-- Content -->
			<div class="flex-1 overflow-y-auto p-4 min-h-0">
				{#if logsModal.loading}
					<div class="flex items-center gap-2 text-co-muted text-xs">
						<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" class="animate-spin">
							<path d="M23 4v6h-6M1 20v-6h6"/><path d="M3.51 9a9 9 0 0114.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0020.49 15"/>
						</svg>
						Caricamento log…
					</div>
				{:else}
					<pre
						bind:this={logsEl}
						class="text-[11px] text-gray-300 font-mono whitespace-pre-wrap leading-relaxed"
					>{logsModal.content}</pre>
				{/if}
			</div>

			<!-- Footer -->
			<div class="px-4 py-2.5 border-t border-co-border flex justify-between items-center shrink-0">
				<button
					on:click={() => logsModal && openLogs(logsModal.name)}
					class="text-xs text-co-muted hover:text-white transition-colors"
				>Ricarica</button>
				<button class="btn-ghost text-xs" on:click={closeLogs}>Chiudi</button>
			</div>
		</div>
	</div>
{/if}

<!-- ── Delete confirm modal ────────────────────────────────────────────────── -->
{#if deleteTarget}
	<!-- svelte-ignore a11y-click-events-have-key-events a11y-no-static-element-interactions -->
	<div
		class="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm"
		on:click={closeDelete}
	>
		<!-- svelte-ignore a11y-click-events-have-key-events a11y-no-static-element-interactions -->
		<div
			class="card w-84 max-w-[90vw] border border-co-border shadow-2xl"
			on:click|stopPropagation
		>
			<div class="flex items-center gap-2.5 mb-3">
				<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#EF4444" stroke-width="2">
					<path d="M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z"/>
					<line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>
				</svg>
				<h3 class="text-sm font-medium">Elimina deployment</h3>
			</div>

			<p class="text-xs text-co-muted leading-relaxed mb-1">
				Sei sicuro di voler eliminare
				<span class="text-white font-medium">{deleteTarget.name}</span>?
			</p>
			<p class="text-xs text-co-muted leading-relaxed mb-4">
				Verranno rimossi il servizio systemd, la configurazione nginx e la directory del progetto.
				<span class="text-red-400">L'operazione è irreversibile.</span>
			</p>

			{#if deleteError}
				<p class="text-xs text-red-400 bg-red-900/20 rounded px-3 py-2 mb-4 border border-red-900/40">
					{deleteError}
				</p>
			{/if}

			<div class="flex justify-end gap-2">
				<button
					class="btn-ghost"
					on:click={closeDelete}
					disabled={deleting}
				>Annulla</button>
				<button
					class="btn text-xs px-3 py-1.5 rounded bg-red-700/80 hover:bg-red-600 text-white border border-red-700 transition-colors disabled:opacity-50"
					on:click={doDelete}
					disabled={deleting}
				>{deleting ? 'Eliminando…' : 'Elimina definitivamente'}</button>
			</div>
		</div>
	</div>
{/if}
