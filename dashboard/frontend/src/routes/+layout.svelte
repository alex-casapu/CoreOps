<script lang="ts">
	import '../app.css';
	import { onMount } from 'svelte';
	import { userStore } from '$lib/stores/user';

	onMount(() => {
		userStore.load();
	});
</script>

<slot />
