<script lang="ts">
	import { onMount, onDestroy, tick } from 'svelte';
	import { api } from '$lib/api';
	import { feedEvents, wsConnected, connectFeed } from '$lib/ws';
	import { userStore } from '$lib/stores/user';

	// ── Types ────────────────────────────────────────────────────────────────

	interface ChatMessage {
		id: string;
		role: 'user' | 'assistant';
		content: string;
		ts: string;
		events?: LiveEvent[];   // WS events captured during this response
		error?: boolean;
	}

	interface LiveEvent {
		type: string;
		data: Record<string, unknown>;
		ts: string;
	}

	// ── State ────────────────────────────────────────────────────────────────

	let messages: ChatMessage[] = [];
	let input    = '';
	let sending  = false;
	let historyLoading = true;
	let botRunning: boolean | null = null;

	// Captures WS events while a request is in-flight
	let snapshotLen = 0;
	let threadEl: HTMLDivElement;
	let inputEl: HTMLTextAreaElement;

	// ── Markdown renderer ────────────────────────────────────────────────────

	function md(raw: string): string {
		if (!raw) return '';
		const ph: string[] = [];
		const save = (html: string) => { ph.push(html); return `\x00${ph.length - 1}\x00`; };
		const esc  = (s: string) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

		// Code blocks
		raw = raw.replace(/```(\w+)?\n?([\s\S]*?)```/g, (_, _l, code) =>
			save(`<pre><code>${esc(code.trim())}</code></pre>`));
		// Inline code
		raw = raw.replace(/`([^`\n]+)`/g, (_, c) => save(`<code>${esc(c)}</code>`));
		// Escape
		raw = esc(raw);
		// Headings → bold
		raw = raw.replace(/^#{1,3} +(.+)$/gm, '<strong>$1</strong>');
		// Bold
		raw = raw.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
		// Italic
		raw = raw.replace(/(?<!\*)\*(?!\*)([^*\n]+?)(?<!\*)\*(?!\*)/g, '<em>$1</em>');
		// Bullets
		raw = raw.replace(/^[-•] (.+)$/gm, '<li>$1</li>');
		// Newlines
		raw = raw.replace(/\n/g, '<br>');
		// Restore
		ph.forEach((h, i) => { raw = raw.replace(`\x00${i}\x00`, h); });
		return raw;
	}

	// ── Event rendering ──────────────────────────────────────────────────────

	function eventIcon(type: string, data: Record<string, unknown>): string {
		switch (type) {
			case 'router_decision': return '→';
			case 'think_and_plan':  return '◆';
			case 'tool_call':       return '⚡';
			case 'tool_result':     return (data.exit_code === null || data.exit_code === 0) ? '✓' : '✗';
			default: return '·';
		}
	}

	function eventLabel(type: string, data: Record<string, unknown>): string {
		switch (type) {
			case 'router_decision':
				return `${data.agent} · ${String(data.model ?? '').split('/').pop()}`;
			case 'think_and_plan':
				return String(data.reasoning ?? '').slice(0, 120) + (String(data.reasoning ?? '').length > 120 ? '…' : '');
			case 'tool_call':
				return `${data.tool}  ${String(data.input ?? '').slice(0, 80)}`;
			case 'tool_result':
				return `${data.tool}  ${String(data.output_preview ?? '').slice(0, 80)}`;
			default:
				return type;
		}
	}

	function eventClass(type: string, data: Record<string, unknown>): string {
		switch (type) {
			case 'router_decision': return 'text-co-subtle';
			case 'think_and_plan':  return 'text-co-accent';
			case 'tool_call':       return 'text-co-yellow';
			case 'tool_result':
				return (data.exit_code === null || data.exit_code === 0)
					? 'text-co-green'
					: 'text-co-red';
			default: return 'text-co-subtle';
		}
	}

	// ── Live events (during request) ─────────────────────────────────────────

	$: liveEvents = sending
		? [...$feedEvents]
			.slice(0, Math.max(0, $feedEvents.length - snapshotLen))
			.reverse()
			.filter(e => e.type !== 'agent_response')
		: [];

	// ── Load history ─────────────────────────────────────────────────────────

	async function loadHistory() {
		historyLoading = true;
		try {
			const res = await api.get<{ messages: Array<{role: string; content: string}> }>(
				'/api/agents/history?limit=40'
			);
			messages = res.messages.map((m, i) => ({
				id: `hist-${i}`,
				role: m.role as 'user' | 'assistant',
				content: m.content,
				ts: ''
			}));
		} catch {
			// silently fail — start with empty history
		} finally {
			historyLoading = false;
			await tick();
			scrollToBottom();
		}
	}

	async function loadStatus() {
		try {
			const res = await api.get<{ running: boolean }>('/api/agents/status');
			botRunning = res.running;
		} catch {
			botRunning = false;
		}
	}

	// ── Send ─────────────────────────────────────────────────────────────────

	async function send() {
		const text = input.trim();
		if (!text || sending) return;

		input = '';
		sending = true;

		// Snapshot WS feed length to capture only events from this request
		snapshotLen = $feedEvents.length;

		// Add user message immediately
		const userMsg: ChatMessage = {
			id: `${Date.now()}-u`,
			role: 'user',
			content: text,
			ts: new Date().toISOString()
		};
		messages = [...messages, userMsg];
		await tick();
		scrollToBottom();

		try {
			const res = await api.post<{ response: string; ok: boolean }>(
				'/api/agents/chat',
				{ message: text }
			);

			// Capture WS events that arrived during this request
			const captured: LiveEvent[] = [...$feedEvents]
				.slice(0, Math.max(0, $feedEvents.length - snapshotLen))
				.reverse()
				.filter(e => e.type !== 'agent_response')
				.map(e => ({ type: e.type, data: e.data, ts: e.timestamp }));

			const assistantMsg: ChatMessage = {
				id: `${Date.now()}-a`,
				role: 'assistant',
				content: res.response,
				ts: new Date().toISOString(),
				events: captured,
				error: !res.ok
			};
			messages = [...messages, assistantMsg];
		} catch (e) {
			messages = [...messages, {
				id: `${Date.now()}-err`,
				role: 'assistant',
				content: e instanceof Error ? e.message : 'Errore di rete.',
				ts: new Date().toISOString(),
				error: true
			}];
		} finally {
			sending = false;
			await tick();
			scrollToBottom();
			inputEl?.focus();
		}
	}

	function handleKey(e: KeyboardEvent) {
		if (e.key === 'Enter' && !e.shiftKey) {
			e.preventDefault();
			send();
		}
	}

	function scrollToBottom() {
		if (threadEl) threadEl.scrollTop = threadEl.scrollHeight;
	}

	// ── Lifecycle ────────────────────────────────────────────────────────────

	onMount(() => {
		loadHistory();
		loadStatus();
		// Connect WS if not already connected
		const tok = $userStore?.token;
		if (tok) connectFeed(tok);
		inputEl?.focus();
	});
</script>

<svelte:head><title>CoreOps — Agent</title></svelte:head>

<!-- Full-height chat layout -->
<div class="flex flex-col" style="height: calc(100vh - 56px - 48px)">

	<!-- ── Status bar ──────────────────────────────────────────────────────── -->
	<div class="flex items-center justify-between px-0 pb-3 shrink-0 border-b border-co-border mb-0">
		<div class="flex items-center gap-4">
			<span class="font-mono font-bold text-sm tracking-tight" style="letter-spacing: -0.5px">&lt;*</span>
			<span class="font-mono uppercase text-[10px] tracking-widest text-co-subtle">CoreOps Agent</span>
			<span class="text-co-border">|</span>
			{#if botRunning === null}
				<span class="tag tag-dim">···</span>
			{:else if botRunning}
				<span class="tag tag-success">● ONLINE</span>
			{:else}
				<span class="tag tag-error">● OFFLINE</span>
			{/if}
		</div>
		<div class="flex items-center gap-3">
			<span class="font-mono uppercase text-[9px] tracking-widest"
				style="color: {$wsConnected ? '#4ade80' : '#555'}">
				{$wsConnected ? '● LIVE' : '○ OFFLINE'}
			</span>
			<button
				class="font-mono text-[10px] text-co-subtle hover:text-white transition-colors"
				on:click={loadHistory}
			>reload</button>
		</div>
	</div>

	<!-- ── Thread ──────────────────────────────────────────────────────────── -->
	<div
		bind:this={threadEl}
		class="flex-1 overflow-y-auto py-4 space-y-5 min-h-0"
	>
		{#if historyLoading}
			<!-- Skeleton -->
			<div class="space-y-4">
				{#each [1,2,3] as _}
					<div class="animate-pulse space-y-1.5">
						<div class="h-2 w-12 bg-co-border rounded"></div>
						<div class="h-3 w-3/4 bg-co-border rounded"></div>
					</div>
				{/each}
			</div>

		{:else if messages.length === 0 && !sending}
			<!-- Empty state -->
			<div class="dot-grid flex flex-col items-center justify-center h-full gap-4 rounded" style="min-height:200px">
				<span class="font-mono font-bold text-3xl text-co-border" style="letter-spacing:-2px">&lt;*</span>
				<p class="font-mono text-xs text-co-subtle">No messages. Start one &gt;</p>
			</div>

		{:else}
			{#each messages as msg (msg.id)}

				{#if msg.role === 'user'}
					<!-- ── User message ───────────────────────────────── -->
					<div class="flex flex-col items-end gap-1">
						<span class="font-mono uppercase text-[9px] tracking-widest text-co-subtle" style="letter-spacing:0.1em">USER</span>
						<div class="max-w-[75%] bg-co-surface border border-co-border px-4 py-3 text-sm leading-relaxed"
							style="border-radius:2px; text-align:right">
							{msg.content}
						</div>
					</div>

				{:else}
					<!-- ── Assistant message ──────────────────────────── -->
					<div class="flex flex-col gap-2">

						<!-- Agent label -->
						<div class="flex items-center gap-2">
							<span class="font-mono font-bold text-sm" style="letter-spacing:-0.5px; color:#f0f0ee">&lt;*</span>
							<span class="font-mono uppercase text-[9px] tracking-widest text-co-subtle">CoreOps</span>
							{#if msg.error}
								<span class="tag tag-error">ERROR</span>
							{/if}
						</div>

						<!-- Events (if any) -->
						{#if msg.events && msg.events.length > 0}
							<div class="border-l-2 border-co-border pl-3 space-y-1 ml-0.5">
								{#each msg.events as ev}
									<div class="flex items-start gap-2 font-mono text-[11px] leading-tight {eventClass(ev.type, ev.data)}">
										<span class="shrink-0 mt-px opacity-70">{eventIcon(ev.type, ev.data)}</span>
										<span class="break-all">{eventLabel(ev.type, ev.data)}</span>
									</div>
								{/each}
							</div>
						{/if}

						<!-- Response text -->
						<div class="max-w-[85%] text-sm leading-relaxed text-[#dddddd] md"
							style="padding-left: 1px"
							>{@html md(msg.content)}</div>

					</div>
				{/if}

			{/each}

			<!-- ── In-flight: live events ─────────────────────────── -->
			{#if sending}
				<div class="flex flex-col gap-2">
					<div class="flex items-center gap-2">
						<span class="font-mono font-bold text-sm" style="letter-spacing:-0.5px; color:#f0f0ee">&lt;*</span>
						<span class="font-mono uppercase text-[9px] tracking-widest text-co-subtle">elaborazione</span>
						<span class="flex gap-0.5">
							{#each [0,1,2] as i}
								<span class="w-1 h-1 rounded-full bg-co-subtle animate-bounce"
									style="animation-delay:{i*0.15}s"></span>
							{/each}
						</span>
					</div>

					{#if liveEvents.length > 0}
						<div class="border-l-2 border-co-border pl-3 space-y-1 ml-0.5">
							{#each liveEvents as ev}
								<div class="flex items-start gap-2 font-mono text-[11px] leading-tight {eventClass(ev.type, ev.data)}">
									<span class="shrink-0 mt-px opacity-70">{eventIcon(ev.type, ev.data)}</span>
									<span class="break-all">{eventLabel(ev.type, ev.data)}</span>
								</div>
							{/each}
						</div>
					{/if}
				</div>
			{/if}
		{/if}
	</div>

	<!-- ── Input ───────────────────────────────────────────────────────────── -->
	<div class="shrink-0 border-t border-co-border pt-3">
		<div class="flex gap-2 items-end">
			<div class="flex-1 flex items-center gap-2 bg-co-surface border border-co-border px-3 py-2"
				style="border-radius:2px">
				<span class="font-mono text-co-subtle text-sm shrink-0 select-none">&gt;</span>
				<textarea
					bind:this={inputEl}
					bind:value={input}
					on:keydown={handleKey}
					disabled={sending}
					placeholder="Scrivi un messaggio…"
					rows="1"
					class="flex-1 bg-transparent text-white font-mono text-sm resize-none focus:outline-none
					       placeholder-co-muted/40 disabled:opacity-50 leading-relaxed"
					style="min-height: 1.5rem; max-height: 8rem; overflow-y: auto"
					on:input={(e) => {
						const t = e.currentTarget;
						t.style.height = 'auto';
						t.style.height = t.scrollHeight + 'px';
					}}
				></textarea>
			</div>
			<button
				on:click={send}
				disabled={sending || !input.trim()}
				class="btn-primary shrink-0 disabled:opacity-30 disabled:cursor-not-allowed"
				style="padding: 9px 18px; height: fit-content"
			>
				{#if sending}
					<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" class="animate-spin shrink-0">
						<path d="M23 4v6h-6M1 20v-6h6"/><path d="M3.51 9a9 9 0 0114.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0020.49 15"/>
					</svg>
				{:else}
					Send &gt;
				{/if}
			</button>
		</div>
		<p class="font-mono text-[10px] text-co-subtle mt-1.5" style="letter-spacing:0.05em">
			Enter per inviare · Shift+Enter per a capo · <span class="text-co-accent">/claude</span> per il modello pesante
		</p>
	</div>

</div>
