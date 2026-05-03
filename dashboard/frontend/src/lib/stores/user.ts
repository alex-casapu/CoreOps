import { writable, derived } from 'svelte/store';
import { browser } from '$app/environment';

export interface JwtUser {
	sub: string;
	email: string;
	role: string;
	exp: number;
}

export interface UserState {
	token: string;
	user: JwtUser;
}

function decodeJwt(token: string): JwtUser | null {
	try {
		const payload = token.split('.')[1];
		return JSON.parse(atob(payload.replace(/-/g, '+').replace(/_/g, '/')));
	} catch {
		return null;
	}
}

function isExpired(user: JwtUser): boolean {
	return Date.now() / 1000 > user.exp;
}

function createUserStore() {
	const { subscribe, set } = writable<UserState | null>(null);

	return {
		subscribe,

		load(): void {
			if (!browser) return;
			const token = localStorage.getItem('coreops_token');
			if (!token) return;
			const user = decodeJwt(token);
			if (!user || isExpired(user)) {
				localStorage.removeItem('coreops_token');
				return;
			}
			set({ token, user });
		},

		save(token: string): boolean {
			if (!browser) return false;
			const user = decodeJwt(token);
			if (!user || isExpired(user)) return false;
			localStorage.setItem('coreops_token', token);
			set({ token, user });
			return true;
		},

		clear(): void {
			if (browser) localStorage.removeItem('coreops_token');
			set(null);
		}
	};
}

export const userStore = createUserStore();
export const token = derived(userStore, ($u) => $u?.token ?? null);
