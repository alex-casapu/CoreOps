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

	const base = import.meta.env.PROD ? 'wss://coreops.casapu.net' : 'ws://localhost:8000';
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
