<script lang="ts">
	import { onMount, onDestroy } from 'svelte';
	import { userStore } from '$lib/stores/user';
	import { api } from '$lib/api';
	import { connectFeed, disconnectFeed, feedEvents, wsConnected } from '$lib/ws';

	// ── Metrics ──────────────────────────────────────────────────────────────

	interface Metrics {
		uptime: string;
		load: { '1m': string; '5m': string; '15m': string };
		memory: { total: string; used: string };
		disk: { total_mb: number; used_mb: number; percent: string };
		cpu_percent: number;
	}

	let metrics: Metrics | null = null;
	let metricsError = false;
	let lastUpdated = '';
	let metricsInterval: ReturnType<typeof setInterval>;

	async function loadMetrics() {
		try {
			metrics = await api.get<Metrics>('/api/metrics');
			metricsError = false;
			lastUpdated = new Date().toLocaleTimeString('it-IT');
		} catch {
			metricsError = true;
		}
	}

	// ── Feed tick (aggiorna timestamp relativi ogni 10s) ──────────────────────

	let tick = 0;
	let tickInterval: ReturnType<typeof setInterval>;

	// ── Lifecycle ─────────────────────────────────────────────────────────────

	onMount(() => {
		const tok = $userStore?.token;
		if (tok) connectFeed(tok);
		loadMetrics();
		metricsInterval = setInterval(loadMetrics, 30_000);
		tickInterval = setInterval(() => tick++, 10_000);
	});

	onDestroy(() => {
		clearInterval(metricsInterval);
		clearInterval(tickInterval);
		disconnectFeed();
	});

	// ── Metric helpers ────────────────────────────────────────────────────────

	function toGb(mb: number | string, decimals = 1): string {
		return (Number(mb) / 1024).toFixed(decimals);
	}

	$: cpuPct = metrics?.cpu_percent ?? 0;
	$: ramTotalGb = metrics ? toGb(metrics.memory.total) : '0';
	$: ramUsedGb  = metrics ? toGb(metrics.memory.used) : '0';
	$: ramPct     = metrics
		? Math.min(100, Math.round((Number(metrics.memory.used) / Number(metrics.memory.total)) * 100))
		: 0;
	$: diskPct      = metrics ? parseInt(metrics.disk.percent) : 0;
	$: diskUsedGb   = metrics ? toGb(metrics.disk.used_mb, 0) : '0';
	$: diskTotalGb  = metrics ? toGb(metrics.disk.total_mb, 0) : '0';
	$: uptimeLabel  = metrics ? formatUptime(metrics.uptime) : '—';

	function formatUptime(raw: string): string {
		return raw
			.replace(/^up /, '')
			.replace(/(\d+) weeks?/, (_, n) => `${n} ${+n === 1 ? 'settimana' : 'settimane'}`)
			.replace(/(\d+) days?/, (_, n) => `${n} ${+n === 1 ? 'giorno' : 'giorni'}`)
			.replace(/(\d+) hours?/, (_, n) => `${n} ${+n === 1 ? 'ora' : 'ore'}`)
			.replace(/(\d+) minutes?/, (_, n) => `${n} min`);
	}

	/** Restituisce il colore HEX della barra in base alla % */
	function barColor(pct: number): string {
		if (pct >= 80) return '#EF4444'; // rosso
		if (pct >= 60) return '#F59E0B'; // giallo
		return '#00FFBB';                // verde
	}

	// ── Feed helpers ──────────────────────────────────────────────────────────

	type FeedEvent = { type: string; timestamp: string; data: Record<string, unknown> };

	function eventIcon(ev: FeedEvent): string {
		switch (ev.type) {
			case 'router_decision': return '🔀';
			case 'think_and_plan':  return '🧠';
			case 'tool_call':       return '⚡';
			case 'tool_result': {
				const code = ev.data.exit_code;
				return code === null || code === 0 ? '✅' : '❌';
			}
			case 'agent_response': return '💬';
			case 'health_check':
				return ev.data.status === 'ok' ? '🏥' : ev.data.status === 'alert' ? '🚨' : '🏥';
			default: return '•';
		}
	}

	function eventColor(ev: FeedEvent): string {
		switch (ev.type) {
			case 'router_decision': return '#6B7280';
			case 'think_and_plan':  return '#7200CF';
			case 'tool_call':       return '#F59E0B';
			case 'tool_result': {
				const code = ev.data.exit_code;
				return code === null || code === 0 ? '#00FFBB' : '#EF4444';
			}
			case 'agent_response': return '#FFFFFF';
			case 'health_check':
				return ev.data.status === 'ok' ? '#00FFBB' : ev.data.status === 'alert' ? '#EF4444' : '#6B7280';
			default: return '#6B7280';
		}
	}

	function eventTitle(ev: FeedEvent): string {
		const d = ev.data;
		switch (ev.type) {
			case 'router_decision': return `Router → ${d.agent}`;
			case 'think_and_plan':  return 'Pianificazione';
			case 'tool_call':       return String(d.tool ?? '');
			case 'tool_result':     return `${d.tool} — exit ${d.exit_code ?? '—'}`;
			case 'agent_response':  return String(d.agent ?? 'Agent');
			case 'health_check':    return `Health — ${d.status}`;
			default:                return ev.type;
		}
	}

	function eventBody(ev: FeedEvent): string {
		const d = ev.data;
		switch (ev.type) {
			case 'router_decision': return `"${String(d.message_preview ?? '').slice(0, 80)}"`;
			case 'think_and_plan':  return String(d.reasoning ?? '').slice(0, 200);
			case 'tool_call':       return String(d.input ?? '').slice(0, 140);
			case 'tool_result':     return String(d.output_preview ?? '').slice(0, 140);
			case 'agent_response':  return String(d.response_preview ?? '').slice(0, 140);
			case 'health_check':    return String(d.detail ?? '').slice(0, 120);
			default:                return JSON.stringify(d).slice(0, 120);
		}
	}

	function timeAgo(iso: string, _tick: number): string {
		const secs = Math.floor((Date.now() - new Date(iso).getTime()) / 1000);
		if (secs < 60)  return `${secs}s fa`;
		const mins = Math.floor(secs / 60);
		if (mins < 60)  return `${mins} min fa`;
		const hrs = Math.floor(mins / 60);
		if (hrs < 24)   return `${hrs}h fa`;
		return `${Math.floor(hrs / 24)}g fa`;
	}
</script>

<svelte:head>
	<title>CoreOps — Overview</title>
</svelte:head>

<!-- ── Metriche VPS ──────────────────────────────────────────────────────── -->
<div class="flex items-center justify-between mb-3">
	<h2 class="text-xs font-medium uppercase tracking-wider text-co-muted">Metriche VPS</h2>
	<div class="flex items-center gap-2">
		{#if lastUpdated}
			<span class="text-xs text-co-muted">aggiornato {lastUpdated}</span>
		{/if}
		<button
			on:click={loadMetrics}
			class="p-1 rounded text-co-muted hover:text-white transition-colors"
			title="Aggiorna"
		>
			<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
				<path d="M23 4v6h-6M1 20v-6h6"/>
				<path d="M3.51 9a9 9 0 0114.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0020.49 15"/>
			</svg>
		</button>
	</div>
</div>

<div class="grid grid-cols-2 gap-3 mb-6">
	{#if metrics === null && !metricsError}
		<!-- Skeleton loader × 4 -->
		{#each [0, 1, 2, 3] as _}
			<div class="card animate-pulse">
				<div class="h-2.5 w-10 bg-co-border rounded mb-4"></div>
				<div class="h-7 w-16 bg-co-border rounded mb-1.5"></div>
				<div class="h-2.5 w-28 bg-co-border rounded mb-4"></div>
				<div class="h-1.5 w-full bg-co-border rounded-full"></div>
			</div>
		{/each}
	{:else if metricsError}
		<div class="col-span-2 card border-red-900/40 text-red-400 text-sm text-center py-6">
			Impossibile caricare le metriche — controlla che il backend sia attivo.
		</div>
	{:else if metrics}
		<!-- CPU -->
		<div class="card">
			<p class="text-[11px] text-co-muted uppercase tracking-wider mb-2">CPU</p>
			<p class="text-3xl font-semibold tabular-nums leading-none mb-1">
				{metrics.cpu_percent.toFixed(1)}<span class="text-lg text-co-muted ml-0.5">%</span>
			</p>
			<p class="text-[11px] text-co-muted mb-3">
				load {metrics.load['1m']} · {metrics.load['5m']} · {metrics.load['15m']}
			</p>
			<div class="h-1.5 rounded-full bg-co-bg overflow-hidden">
				<div
					class="h-full rounded-full transition-all duration-700"
					style="width:{Math.min(cpuPct, 100)}%; background-color:{barColor(cpuPct)}"
				></div>
			</div>
		</div>

		<!-- RAM -->
		<div class="card">
			<p class="text-[11px] text-co-muted uppercase tracking-wider mb-2">RAM</p>
			<p class="text-3xl font-semibold tabular-nums leading-none mb-1">
				{ramPct}<span class="text-lg text-co-muted ml-0.5">%</span>
			</p>
			<p class="text-[11px] text-co-muted mb-3">{ramUsedGb} / {ramTotalGb} GB</p>
			<div class="h-1.5 rounded-full bg-co-bg overflow-hidden">
				<div
					class="h-full rounded-full transition-all duration-700"
					style="width:{ramPct}%; background-color:{barColor(ramPct)}"
				></div>
			</div>
		</div>

		<!-- Disco -->
		<div class="card">
			<p class="text-[11px] text-co-muted uppercase tracking-wider mb-2">Disco</p>
			<p class="text-3xl font-semibold tabular-nums leading-none mb-1">
				{diskPct}<span class="text-lg text-co-muted ml-0.5">%</span>
			</p>
			<p class="text-[11px] text-co-muted mb-3">{diskUsedGb} / {diskTotalGb} GB</p>
			<div class="h-1.5 rounded-full bg-co-bg overflow-hidden">
				<div
					class="h-full rounded-full transition-all duration-700"
					style="width:{diskPct}%; background-color:{barColor(diskPct)}"
				></div>
			</div>
		</div>

		<!-- Uptime -->
		<div class="card">
			<p class="text-[11px] text-co-muted uppercase tracking-wider mb-2">Uptime</p>
			<p class="text-xl font-semibold leading-snug mb-1">{uptimeLabel}</p>
			<p class="text-[11px] text-co-muted">
				{metrics.load['1m']} load medio (1m)
			</p>
		</div>
	{/if}
</div>

<!-- ── Activity Feed ─────────────────────────────────────────────────────── -->
<div class="flex items-center justify-between mb-3">
	<h2 class="text-xs font-medium uppercase tracking-wider text-co-muted">Activity Feed</h2>
	<span class="flex items-center gap-1.5 text-xs" style="color:{$wsConnected ? '#00FFBB' : '#6B7280'}">
		<span
			class="w-1.5 h-1.5 rounded-full {$wsConnected ? 'animate-pulse' : ''}"
			style="background-color:{$wsConnected ? '#00FFBB' : '#6B7280'}"
		></span>
		{$wsConnected ? 'LIVE' : 'offline'}
	</span>
</div>

<div class="card p-0 overflow-hidden" style="max-height: max(28rem, calc(100vh - 26rem));">
	{#if $feedEvents.length === 0}
		<div class="flex flex-col items-center justify-center py-16 gap-2">
			<span class="text-2xl opacity-30">{$wsConnected ? '📡' : '🔌'}</span>
			<p class="text-xs text-co-muted">
				{$wsConnected ? 'In attesa di eventi...' : 'WebSocket non connesso'}
			</p>
		</div>
	{:else}
		<div class="overflow-y-auto divide-y divide-co-border" style="max-height: inherit;">
			{#key tick}
				{#each $feedEvents as ev (ev.timestamp + ev.type)}
					{@const icon  = eventIcon(ev)}
					{@const color = eventColor(ev)}
					{@const title = eventTitle(ev)}
					{@const body  = eventBody(ev)}
					<div class="flex items-start gap-3 px-4 py-3 hover:bg-white/[0.025] transition-colors">
						<!-- Icon -->
						<span class="text-base shrink-0 mt-0.5 leading-none">{icon}</span>

						<!-- Content -->
						<div class="flex-1 min-w-0">
							<div class="flex items-baseline justify-between gap-2 mb-0.5">
								<span class="text-xs font-medium truncate" style="color:{color}">{title}</span>
								<span class="text-[10px] text-co-muted shrink-0 tabular-nums">
									{timeAgo(ev.timestamp, tick)}
								</span>
							</div>
							{#if body}
								<p class="text-xs text-gray-400 break-all leading-relaxed font-mono">{body}</p>
							{/if}
						</div>
					</div>
				{/each}
			{/key}
		</div>
	{/if}
</div>
