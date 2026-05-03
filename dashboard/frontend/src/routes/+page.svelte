<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/stores';
	import { userStore } from '$lib/stores/user';

	onMount(() => {
		// Intercetta il token OAuth dal query param (Google callback → DASHBOARD_URL?token=...)
		const urlToken = $page.url.searchParams.get('token');
		if (urlToken) {
			const ok = userStore.save(urlToken);
			goto(ok ? '/dashboard' : '/login', { replaceState: true });
			return;
		}

		// Sessione esistente in localStorage
		userStore.load();
		let current: unknown = null;
		const unsub = userStore.subscribe((s) => (current = s));
		unsub(); // legge il valore corrente in modo sincrono
		goto(current ? '/dashboard' : '/login', { replaceState: true });
	});
</script>
