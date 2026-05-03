<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '$lib/api';

	interface AgentStatus {
		running: boolean;
		pid: string | null;
	}

	interface Message {
		role: 'user' | 'assistant';
		content: string;
	}

	let status: AgentStatus | null = null;
	let messages: Message[] = [];
	let loadingStatus = true;
	let loadingHistory = true;
	let errorStatus = '';
	let errorHistory = '';

	async function loadStatus() {
		loadingStatus = true;
		errorStatus = '';
		try {
			status = await api.get<AgentStatus>('/api/agents/status');
		} catch (e) {
			errorStatus = e instanceof Error ? e.message : 'Errore';
		} finally {
			loadingStatus = false;
		}
	}

	async function loadHistory() {
		loadingHistory = true;
		errorHistory = '';
		try {
			const res = await api.get<{ messages: Message[] }>('/api/agents/history?limit=30');
			messages = res.messages;
		} catch (e) {
			errorHistory = e instanceof Error ? e.message : 'Errore';
		} finally {
			loadingHistory = false;
		}
	}

	onMount(() => {
		loadStatus();
		loadHistory();
	});

	function truncate(s: string, n = 300) {
		return s.length > n ? s.slice(0, n) + '…' : s;
	}
</script>

<svelte:head>
	<title>CoreOps — Agenti</title>
</svelte:head>

<div class="space-y-4">
	<!-- Status card -->
	<div class="card">
		<div class="flex items-center justify-between">
			<div>
				<h2 class="text-sm font-medium mb-0.5">CoreOps Bot</h2>
				<p class="text-xs text-co-muted">python bot.py — Telegram polling</p>
			</div>

			{#if loadingStatus}
				<span class="text-xs text-co-muted">Caricamento...</span>
			{:else if errorStatus}
				<span class="text-xs text-red-400">{errorStatus}</span>
			{:else if status}
				<div class="flex items-center gap-3">
					<span class="flex items-center gap-1.5 text-sm {status.running ? 'text-co-green' : 'text-co-muted'}">
						<span class="w-2 h-2 rounded-full {status.running ? 'bg-co-green animate-pulse' : 'bg-co-muted'}"></span>
						{status.running ? `running · PID ${status.pid}` : 'stopped'}
					</span>
					<button on:click={loadStatus} class="btn-ghost">
						<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
							<path d="M23 4v6h-6M1 20v-6h6"/><path d="M3.51 9a9 9 0 0114.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0020.49 15"/>
						</svg>
					</button>
				</div>
			{/if}
		</div>

		<div class="mt-3 pt-3 border-t border-co-border">
			<p class="text-xs text-co-muted">
				Per avviare o fermare il bot usa il terminale SSH o
				<span class="font-mono text-co-accent">systemctl start/stop coreops</span>.
			</p>
		</div>
	</div>

	<!-- Conversation history -->
	<div class="card">
		<div class="flex items-center justify-between mb-3">
			<h2 class="text-sm font-medium">Conversazioni recenti</h2>
			<button on:click={loadHistory} class="btn-ghost" disabled={loadingHistory}>
				<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" class="{loadingHistory ? 'animate-spin' : ''}">
					<path d="M23 4v6h-6M1 20v-6h6"/><path d="M3.51 9a9 9 0 0114.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0020.49 15"/>
				</svg>
				Aggiorna
			</button>
		</div>

		{#if loadingHistory}
			<p class="text-xs text-co-muted py-4 text-center">Caricamento...</p>
		{:else if errorHistory}
			<p class="text-xs text-red-400">{errorHistory}</p>
		{:else if messages.length === 0}
			<p class="text-xs text-co-muted py-4 text-center">Nessuna conversazione salvata.</p>
		{:else}
			<div class="space-y-2 max-h-[32rem] overflow-y-auto pr-1">
				{#each messages as msg}
					<div class="flex gap-2.5 {msg.role === 'assistant' ? 'flex-row-reverse' : ''}">
						<span class="shrink-0 mt-0.5 text-[10px] font-medium px-1.5 py-0.5 rounded
						             {msg.role === 'user'
						               ? 'bg-white/5 text-co-muted'
						               : 'bg-co-accent/15 text-co-accent'}">
							{msg.role === 'user' ? 'U' : 'A'}
						</span>
						<div class="text-xs leading-relaxed text-gray-300 max-w-[85%]
						            {msg.role === 'assistant' ? 'text-right' : ''}">
							{truncate(msg.content)}
						</div>
					</div>
				{/each}
			</div>
		{/if}
	</div>
</div>
