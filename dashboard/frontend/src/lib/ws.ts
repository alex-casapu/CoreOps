import { writable } from 'svelte/store';
import { browser } from '$app/environment';
import { goto } from '$app/navigation';
import { userStore } from '$lib/stores/user';

export interface FeedEvent {
	type: string;
	timestamp: string;
	data: Record<string, unknown>;
}

export const feedEvents = writable<FeedEvent[]>([]);
export const wsConnected = writable(false);

let socket: WebSocket | null = null;
let pingTimer: ReturnType<typeof setInterval> | null = null;
let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
let activeToken = '';

function clearTimers() {
	if (pingTimer) clearInterval(pingTimer);
	if (reconnectTimer) clearTimeout(reconnectTimer);
	pingTimer = null;
	reconnectTimer = null;
}

export function connectFeed(jwtToken: string): void {
	if (!browser) return;
	activeToken = jwtToken;
	if (socket) {
		socket.onclose = null; // prevent auto-reconnect on manual close
		socket.close();
	}
	clearTimers();

	// Derive WebSocket URL from current page origin — works on any domain.
	const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
	const base  = import.meta.env.DEV
		? 'ws://localhost:8000'
		: `${proto}//${window.location.host}`;
	socket = new WebSocket(`${base}/ws/feed?token=${jwtToken}`);

	socket.onopen = () => {
		wsConnected.set(true);
		pingTimer = setInterval(() => {
			if (socket?.readyState === WebSocket.OPEN) socket.send('ping');
		}, 25_000);
	};

	socket.onclose = (event) => {
		wsConnected.set(false);
		clearTimers();
		// Code 4001 = JWT non valido o scaduto — non riconnettere, vai al login
		if (event.code === 4001) {
			userStore.clear();
			goto('/login');
			return;
		}
		reconnectTimer = setTimeout(() => connectFeed(activeToken), 3_000);
	};

	socket.onerror = () => socket?.close();

	socket.onmessage = (e) => {
		try {
			const event: FeedEvent = JSON.parse(e.data);
			feedEvents.update((evs) => [event, ...evs].slice(0, 100));
		} catch {
			// ignore malformed messages
		}
	};
}

export function disconnectFeed(): void {
	clearTimers();
	if (socket) {
		socket.onclose = null;
		socket.close();
		socket = null;
	}
	wsConnected.set(false);
}
