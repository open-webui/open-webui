<script lang="ts">
	import { settings } from '$lib/stores';

	export let token;
	export let done = true;

	let raw = '';
	let stableLength = 0;

	const update = (nextRaw: string, isDone: boolean) => {
		if (isDone) {
			raw = nextRaw;
			stableLength = nextRaw.length;
		} else if (nextRaw !== raw) {
			stableLength = nextRaw.startsWith(raw) ? raw.length : nextRaw.length;
			raw = nextRaw;
		}
	};

	$: update(token?.raw ?? '', done);
</script>

{#if done || !($settings?.chatFadeStreamingText ?? true)}
	{raw}
{:else}
	{raw.slice(0, stableLength)}{#if stableLength < raw.length}{#key raw.length}<span
				class="fade-in-token">{raw.slice(stableLength)}</span
			>{/key}{/if}
{/if}
