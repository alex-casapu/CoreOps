import { get } from 'svelte/store';
import { browser } from '$app/environment';
import { goto } from '$app/navigation';
import { token, userStore } from '$lib/stores/user';

// Always use relative URLs — nginx proxies /api/ and /auth/ to the backend.
// Works in dev (Vite proxy), production (nginx), and any custom domain.
const BASE = '';

async function apiFetch<T>(path: string, options: RequestInit = {}): Promise<T> {
	// Legge il token dallo store; se lo store non è ancora popolato (race con onMount)
	// usa localStorage come fallback diretto.
	const t = get(token) ?? (browser ? localStorage.getItem('coreops_token') : null);

	const res = await fetch(`${BASE}${path}`, {
		...options,
		headers: {
			'Content-Type': 'application/json',
			...(t ? { Authorization: `Bearer ${t}` } : {}),
			...(options.headers as Record<string, string> | undefined)
		}
	});

	if (res.status === 401) {
		userStore.clear();
		goto('/login');
		throw new Error('Sessione scaduta');
	}

	if (!res.ok) {
		const text = await res.text().catch(() => '');
		throw new Error(`HTTP ${res.status}: ${text}`);
	}

	return res.json() as Promise<T>;
}

export const api = {
	get<T>(path: string): Promise<T> {
		return apiFetch<T>(path);
	},
	post<T>(path: string, body?: unknown): Promise<T> {
		return apiFetch<T>(path, {
			method: 'POST',
			body: body !== undefined ? JSON.stringify(body) : undefined
		});
	},
	delete<T>(path: string): Promise<T> {
		return apiFetch<T>(path, { method: 'DELETE' });
	}
};
